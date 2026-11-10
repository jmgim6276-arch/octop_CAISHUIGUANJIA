import { Button, Drawer, Form, Input, Space } from "antd";
import { useTranslation } from "react-i18next";
import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";
import timezone from "dayjs/plugin/timezone";
import type {
  CompanyAccount,
  CompanyMember,
} from "../../api/modules/companyAccounts";
import { companyAccountsApi } from "../../api/modules/companyAccounts";
import { authApi } from "../../api/modules/auth";
import { apiErrorMessage } from "../../utils/apiError";
import { useState } from "react";
import styles from "./index.module.less";

dayjs.extend(utc);
dayjs.extend(timezone);

export type AccountForm =
  | { kind: "create" }
  | { kind: "edit"; account: CompanyAccount }
  | { kind: "member"; account: CompanyAccount }
  | { kind: "reset"; account: CompanyAccount; member: CompanyMember }
  | { kind: "password" };

interface Values {
  name: string;
  contact: string;
  expiry: string;
  username: string;
  display_name: string;
  password: string;
  old_password: string;
}

/** Keyed by operation in the parent: credentials are discarded when the drawer closes. */
export default function AccountForms({
  operation,
  zone,
  onClose,
  onSaved,
}: {
  operation: AccountForm;
  zone: string;
  onClose: () => void;
  onSaved: (passwordChanged: boolean) => Promise<void>;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [form] = Form.useForm<Values>();
  const account = "account" in operation ? operation.account : null;
  const customerFields =
    operation.kind === "create" || operation.kind === "edit";
  const passwordOnly =
    operation.kind === "reset" || operation.kind === "password";
  const passwordRules = [
    { required: true, message: t("companyAccounts.required") },
    {
      pattern: /^(?=.*[A-Za-z])(?=.*\d).{8,200}$/,
      message: t("companyAccounts.passwordHint"),
    },
  ];
  const save = async (v: Values) => {
    setBusy(true);
    setError("");
    try {
      if (operation.kind === "password") {
        await authApi.changePassword(v.old_password, v.password);
      } else if (operation.kind === "reset") {
        await companyAccountsApi.resetPassword(
          operation.account.account_id,
          operation.member.member_id,
          v.password,
        );
      } else if (operation.kind === "member") {
        await companyAccountsApi.addMember(operation.account.account_id, {
          username: v.username.trim(),
          display_name: v.display_name?.trim() || "",
          password: v.password,
        });
      } else {
        const expires_at = dayjs.tz(v.expiry, zone).unix();
        if (!Number.isFinite(expires_at) || expires_at <= Date.now() / 1000) {
          throw new Error(t("companyAccounts.futureExpiry"));
        }
        const fields = {
          name: v.name.trim(),
          contact: v.contact?.trim() || "",
          expires_at,
        };
        if (operation.kind === "edit") {
          await companyAccountsApi.update(operation.account.account_id, {
            ...fields,
            enabled: Boolean(operation.account.enabled),
            activate: operation.account.license_type === "trial",
          });
        } else {
          await companyAccountsApi.create({
            ...fields,
            username: v.username.trim(),
            display_name: v.display_name?.trim() || "",
            password: v.password,
          });
        }
      }
      await onSaved(operation.kind === "password");
    } catch (err) {
      setError(apiErrorMessage(err, t("companyAccounts.saveFailed"), t));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Drawer
      open
      title={t(
        operation.kind === "edit" && account?.license_type === "trial"
          ? "companyAccounts.activate"
          : `companyAccounts.form.${operation.kind}`,
      )}
      onClose={busy ? undefined : onClose}
      width={480}
      destroyOnHidden
      rootClassName={styles.drawer}
      footer={
        <Space>
          <Button onClick={onClose} disabled={busy}>
            {t("companyAccounts.cancel")}
          </Button>
          <Button type="primary" loading={busy} onClick={() => form.submit()}>
            {t("companyAccounts.save")}
          </Button>
        </Space>
      }
    >
      {operation.kind === "edit" && account?.license_type === "trial" && (
        <p className={styles.formContext}>
          {t("companyAccounts.activationHint")}
        </p>
      )}
      {account && (
        <p className={styles.formContext}>
          {account.name}
          {operation.kind === "reset" ? ` · ${operation.member.username}` : ""}
        </p>
      )}
      <Form
        form={form}
        layout="vertical"
        onFinish={save}
        initialValues={{
          name: account?.name ?? "",
          contact: account?.contact ?? "",
          expiry: dayjs
            .unix(
              account?.expires_at ??
                Math.floor(Date.now() / 1000) + 365 * 86400,
            )
            .tz(zone)
            .format("YYYY-MM-DDTHH:mm"),
        }}
      >
        {customerFields && (
          <>
            <Form.Item
              name="name"
              label={t("companyAccounts.customerName")}
              rules={[
                {
                  required: true,
                  whitespace: true,
                  message: t("companyAccounts.required"),
                },
              ]}
            >
              <Input maxLength={160} autoFocus />
            </Form.Item>
            <Form.Item name="contact" label={t("companyAccounts.contact")}>
              <Input maxLength={200} />
            </Form.Item>
            <Form.Item
              name="expiry"
              label={t("companyAccounts.expiryZone", { zone })}
              rules={[
                { required: true, message: t("companyAccounts.required") },
              ]}
            >
              <Input type="datetime-local" />
            </Form.Item>
          </>
        )}
        {!passwordOnly && operation.kind !== "edit" && (
          <>
            <Form.Item
              name="username"
              label={t(
                operation.kind === "create"
                  ? "companyAccounts.ownerUsername"
                  : "companyAccounts.username",
              )}
              rules={[
                {
                  required: true,
                  whitespace: true,
                  message: t("companyAccounts.required"),
                },
              ]}
            >
              <Input maxLength={64} autoComplete="off" />
            </Form.Item>
            <Form.Item
              name="display_name"
              label={t("companyAccounts.displayName")}
            >
              <Input maxLength={120} />
            </Form.Item>
          </>
        )}
        {operation.kind === "password" && (
          <Form.Item
            name="old_password"
            label={t("companyAccounts.oldPassword")}
            rules={[{ required: true, message: t("companyAccounts.required") }]}
          >
            <Input.Password autoComplete="current-password" />
          </Form.Item>
        )}
        {operation.kind !== "edit" && (
          <>
            <Form.Item
              name="password"
              label={t("companyAccounts.newPassword")}
              rules={passwordRules}
              extra={t("companyAccounts.passwordHint")}
            >
              <Input.Password autoComplete="new-password" maxLength={200} />
            </Form.Item>
            <Form.Item
              name="confirm"
              label={t("companyAccounts.confirmPassword")}
              dependencies={["password"]}
              rules={[
                { required: true, message: t("companyAccounts.required") },
                ({ getFieldValue }) => ({
                  validator(_, value) {
                    return !value || getFieldValue("password") === value
                      ? Promise.resolve()
                      : Promise.reject(
                          new Error(t("companyAccounts.passwordMismatch")),
                        );
                  },
                }),
              ]}
            >
              <Input.Password autoComplete="new-password" maxLength={200} />
            </Form.Item>
          </>
        )}
        {passwordOnly && (
          <p className={styles.muted}>{t("companyAccounts.passwordRevokes")}</p>
        )}
        {error && (
          <p role="alert" className={styles.error}>
            {error}
          </p>
        )}
      </Form>
    </Drawer>
  );
}
