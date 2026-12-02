import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Form,
  InputNumber,
  Select,
  Skeleton,
  Switch,
} from "antd";
import { useTranslation } from "react-i18next";
import {
  companyAccountsApi,
  type CompanyAccount,
} from "../../api/modules/companyAccounts";
import {
  companyModelsApi as api,
  type AccountModelStatus,
} from "../../api/modules/companyModels";
import { useServerTimezone } from "../../hooks/useServerTimezone";
import { formatServerDateTime } from "../../utils/formatMessageTime";
import { apiErrorMessage } from "../../utils/apiError";
import styles from "./index.module.less";

export default function CustomerGrant({
  onDirty,
}: {
  onDirty: (value: boolean) => void;
}) {
  const { t } = useTranslation();
  const zone = useServerTimezone();
  const [accounts, setAccounts] = useState<CompanyAccount[]>([]);
  const [selected, setSelected] = useState<string>();
  const [status, setStatus] = useState<AccountModelStatus | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [form] = Form.useForm<{ enabled: boolean; token_allowance: number }>();
  useEffect(() => {
    let active = true;
    companyAccountsApi
      .list()
      .then((result) => {
        if (active) setAccounts(result);
      })
      .catch((err) => {
        if (active)
          setError(apiErrorMessage(err, t("companyModels.loadFailed"), t));
      });
    return () => {
      active = false;
    };
  }, [t]);
  useEffect(() => {
    onDirty(dirty || busy);
    return () => onDirty(false);
  }, [onDirty, dirty, busy]);
  useEffect(() => {
    let active = true;
    setStatus(null);
    setError("");
    setNotice("");
    form.resetFields();
    if (!selected) return;
    setLoading(true);
    api
      .account(selected)
      .then((result) => {
        if (!active) return;
        setStatus(result);
        if (result.grant)
          form.setFieldsValue({
            enabled: Boolean(result.grant.enabled),
            token_allowance: result.grant.token_allowance,
          });
      })
      .catch((err) => {
        if (active)
          setError(apiErrorMessage(err, t("companyModels.loadFailed"), t));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [selected, t, form]);
  const mutate = async (save: () => Promise<unknown>) => {
    if (!selected) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await save();
      const result = await api.account(selected);
      setStatus(result);
      if (result.grant)
        form.setFieldsValue({
          enabled: Boolean(result.grant.enabled),
          token_allowance: result.grant.token_allowance,
        });
      setDirty(false);
      setNotice(t("companyModels.saved"));
    } catch (err) {
      setError(apiErrorMessage(err, t("companyModels.saveFailed"), t));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Form
      form={form}
      layout="vertical"
      disabled={busy}
      onValuesChange={() => setDirty(true)}
      onFinish={(values) => {
        if (status?.grant)
          void mutate(() => api.updateGrant(status.account_id, values));
      }}
    >
      <p>{t("companyModels.grantHint")}</p>
      <Form.Item label={t("companyModels.customer")}>
        <Select
          showSearch
          optionFilterProp="label"
          disabled={dirty || busy}
          value={selected}
          onChange={setSelected}
          options={accounts.map((account) => ({
            value: account.account_id,
            label: `${
              account.members.find((member) => member.kind === "owner")
                ?.username || account.name
            } · ${account.account_id}`,
          }))}
        />
      </Form.Item>
      {error && <Alert type="error" showIcon message={error} />}
      {notice && <Alert type="success" showIcon message={notice} />}
      {loading ? (
        <Skeleton active />
      ) : (
        status && (
          <>
            <p>
              {t("companyModels.keyId")}:{" "}
              {status.key_id || t("companyModels.noBinding")}
            </p>
            {(!status.grant || !status.key_id) && (
              <Button
                type="primary"
                loading={busy}
                disabled={dirty}
                onClick={() =>
                  void mutate(() => api.prepare(status.account_id))
                }
              >
                {t(
                  status.grant
                    ? "companyModels.allocateKey"
                    : "companyModels.prepare",
                )}
              </Button>
            )}
            {status.grant && (
              <div className={styles.editor}>
                <p>
                  {t(
                    status.grant.phase === "trial"
                      ? "companyModels.trialGrant"
                      : "companyModels.paidGrant",
                  )}{" "}
                  ·{" "}
                  {t("companyModels.expires", {
                    date: formatServerDateTime(status.grant.expires_at, zone),
                  })}
                </p>
                <div className={styles.fields}>
                  <Form.Item
                    name="token_allowance"
                    label={t("companyModels.allowance")}
                    rules={[{ required: true }]}
                    extra={t("companyModels.allowanceHint")}
                  >
                    <InputNumber
                      min={0}
                      max={10 ** 15}
                      precision={0}
                      className={styles.number}
                    />
                  </Form.Item>
                  <Form.Item
                    name="enabled"
                    label={t("companyModels.grantEnabled")}
                    valuePropName="checked"
                  >
                    <Switch />
                  </Form.Item>
                </div>
                <div className={styles.actions}>
                  <Button type="primary" htmlType="submit" loading={busy}>
                    {t("companyModels.saveGrant")}
                  </Button>
                  <Button
                    onClick={() => {
                      form.setFieldsValue({
                        enabled: Boolean(status.grant?.enabled),
                        token_allowance: status.grant?.token_allowance,
                      });
                      setDirty(false);
                    }}
                  >
                    {t("companyModels.cancel")}
                  </Button>
                </div>
              </div>
            )}
          </>
        )
      )}
    </Form>
  );
}
