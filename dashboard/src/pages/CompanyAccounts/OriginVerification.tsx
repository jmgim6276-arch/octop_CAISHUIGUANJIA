import { useRef, useState } from "react";
import { Alert, Checkbox, Form, Input, Modal, Select } from "antd";
import { useTranslation } from "react-i18next";
import {
  companyAccountsApi,
  type CompanyAccount,
  type CompanyMember,
} from "../../api/modules/companyAccounts";
import { apiErrorMessage } from "../../utils/apiError";
export default function OriginVerification({
  account,
  member,
  onClose,
  onSaved,
}: {
  account: CompanyAccount;
  member: CompanyMember;
  onClose: () => void;
  onSaved: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const [form] = Form.useForm<{
    origin: "personal" | "company_created";
    evidence: string;
    confirmed: boolean;
  }>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pending = useRef(false);
  const save = async (values: {
    origin: "personal" | "company_created";
    evidence: string;
  }) => {
    if (pending.current) return;
    pending.current = true;
    setBusy(true);
    setError("");
    try {
      await companyAccountsApi.verifyOrigin(
        account.account_id,
        member.member_id,
        values.origin,
        values.evidence.trim(),
      );
      await onSaved();
    } catch (err) {
      setError(apiErrorMessage(err, t("companyAccounts.saveFailed"), t));
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };
  return (
    <Modal
      open
      title={t("companyMembership.verifyOrigin")}
      onCancel={() => {
        if (!busy) onClose();
      }}
      onOk={() => form.submit()}
      confirmLoading={busy}
      closable={!busy}
      maskClosable={false}
      cancelButtonProps={{ disabled: busy }}
    >
      <p>
        {account.name} · {member.username}
      </p>
      <Alert
        type="warning"
        showIcon
        message={t("companyMembership.originVerificationHint")}
      />
      {error && <Alert type="error" showIcon message={error} />}
      <Form form={form} layout="vertical" onFinish={save} disabled={busy}>
        <Form.Item
          name="origin"
          label={t("companyMembership.originLabel")}
          rules={[{ required: true }]}
        >
          <Select
            options={[
              {
                value: "personal",
                label: t("companyMembership.origin_personal"),
              },
              {
                value: "company_created",
                label: t("companyMembership.origin_company_created"),
              },
            ]}
          />
        </Form.Item>
        <Form.Item
          name="evidence"
          label={t("companyMembership.verificationEvidence")}
          rules={[
            { required: true, whitespace: true },
            {
              validator: (_, value) =>
                (value?.trim().length || 0) >= 20
                  ? Promise.resolve()
                  : Promise.reject(
                      new Error(t("companyMembership.evidenceLength")),
                    ),
            },
          ]}
        >
          <Input.TextArea
            maxLength={2000}
            showCount
            autoSize={{ minRows: 3, maxRows: 7 }}
          />
        </Form.Item>
        <Form.Item
          name="confirmed"
          valuePropName="checked"
          rules={[
            {
              validator: (_, value) =>
                value === true
                  ? Promise.resolve()
                  : Promise.reject(
                      new Error(t("companyMembership.acceptRequired")),
                    ),
            },
          ]}
        >
          <Checkbox>{t("companyMembership.originVerifiedConsent")}</Checkbox>
        </Form.Item>
      </Form>
    </Modal>
  );
}
