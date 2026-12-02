import IssuanceRecovery from "./IssuanceRecovery";
import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Checkbox,
  Drawer,
  Form,
  Input,
  InputNumber,
} from "antd";
import { useTranslation } from "react-i18next";
import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";
import timezone from "dayjs/plugin/timezone";
import {
  companyModelsApi as api,
  type CompanyModelKey,
  type KeyReuseCheck,
} from "../../api/modules/companyModels";
import { apiErrorMessage } from "../../utils/apiError";
import { useServerTimezone } from "../../hooks/useServerTimezone";
import { formatServerDateTime } from "../../utils/formatMessageTime";
import styles from "./index.module.less";

dayjs.extend(utc);
dayjs.extend(timezone);
interface Evidence {
  usage: number;
  measured: string;
  stopped: boolean;
  reconciled: boolean;
  expired: boolean;
  note: string;
}
export default function KeyLifecycle({
  modelKey,
  onClose,
  onSaved,
  onDirty,
}: {
  modelKey: CompanyModelKey;
  onClose: () => void;
  onSaved: () => void;
  onDirty: (value: boolean) => void;
}) {
  const { t } = useTranslation();
  const zone = useServerTimezone();
  const reuse = modelKey.lifecycle === "retired";
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [check, setCheck] = useState<KeyReuseCheck | null>(null);
  const [expired, setExpired] = useState(false);
  const [form] = Form.useForm<Evidence>();
  useEffect(() => {
    onDirty(true);
    return () => onDirty(false);
  }, [onDirty]);
  useEffect(() => {
    if (!check) return;
    const update = () => setExpired(Date.now() >= check.expires_at * 1000);
    update();
    const timer = setInterval(update, 1000);
    return () => clearInterval(timer);
  }, [check]);
  const validate = async () => {
    setBusy(true);
    setError("");
    setCheck(null);
    form.resetFields(["usage", "measured", "expired"]);
    try {
      setCheck(await api.validateReuse(modelKey.key_id));
    } catch (err) {
      setError(apiErrorMessage(err, t("companyModels.saveFailed"), t));
    } finally {
      setBusy(false);
    }
  };
  const save = async (values: Evidence) => {
    if (reuse && (!check || expired)) return;
    setBusy(true);
    setError("");
    try {
      const measuredAt = dayjs.tz(values.measured, zone).unix();
      if (reuse && check) {
        await api.reuseKey(modelKey.key_id, {
          check_id: check.check_id,
          usage_baseline: values.usage,
          measured_at: measuredAt,
          all_credentials_expired: values.expired,
          note: values.note.trim(),
        });
      } else {
        await api.retireKey(modelKey.key_id, {
          final_usage: values.usage,
          cutoff_at: measuredAt,
          upstream_stopped: values.stopped,
          requests_reconciled: values.reconciled,
          note: values.note.trim(),
        });
      }
      onSaved();
      onClose();
    } catch (err) {
      setError(apiErrorMessage(err, t("companyModels.saveFailed"), t));
    } finally {
      setBusy(false);
    }
  };
  const checked = [
    {
      validator: (_: unknown, value: boolean) =>
        value
          ? Promise.resolve()
          : Promise.reject(new Error(t("companyModels.confirmEvidence"))),
    },
  ];
  return (
    <Drawer
      open
      width={560}
      title={t(reuse ? "companyModels.reuseKey" : "companyModels.retireKey")}
      onClose={busy ? undefined : onClose}
      closable={!busy}
      maskClosable={false}
      keyboard={!busy}
    >
      <p>
        {modelKey.key_id} · {modelKey.workspace}
      </p>
      <Alert
        showIcon
        type="info"
        message={t(
          reuse ? "companyModels.reuseHint" : "companyModels.retirementHint",
        )}
      />
      {error && <Alert showIcon type="error" message={error} />}
      {reuse && (
        <>
          <p>{t("companyModels.reuseValidationHint")}</p>
          <Button loading={busy} onClick={() => void validate()}>
            {t("companyModels.validateReuse")}
          </Button>
          {check && (
            <p role="status">
              {t(
                expired
                  ? "companyModels.reuseExpired"
                  : "companyModels.reuseValidUntil",
                {
                  date: formatServerDateTime(check.expires_at, zone),
                },
              )}
            </p>
          )}
        </>
      )}
      {!reuse && (
        <IssuanceRecovery
          keyId={modelKey.key_id}
          onBusy={setBusy}
          disabled={busy}
        />
      )}
      <Form
        form={form}
        layout="vertical"
        disabled={busy || (reuse && (!check || expired))}
        onFinish={(values) => void save(values)}
      >
        <Form.Item
          name="usage"
          label={t(
            reuse ? "companyModels.usageBaseline" : "companyModels.finalUsage",
          )}
          rules={[{ required: true }]}
          extra={t("companyModels.usageEvidenceHint")}
        >
          <InputNumber
            min={0}
            max={10 ** 15}
            precision={0}
            className={styles.number}
          />
        </Form.Item>
        <Form.Item
          name="measured"
          label={t("companyModels.reconciledAt", { zone })}
          rules={[{ required: true }]}
        >
          <Input type="datetime-local" step={1} />
        </Form.Item>
        {reuse ? (
          <Form.Item name="expired" valuePropName="checked" rules={checked}>
            <Checkbox>{t("companyModels.credentialsExpired")}</Checkbox>
          </Form.Item>
        ) : (
          <>
            <Form.Item name="stopped" valuePropName="checked" rules={checked}>
              <Checkbox>{t("companyModels.upstreamStopped")}</Checkbox>
            </Form.Item>
            <Form.Item
              name="reconciled"
              valuePropName="checked"
              rules={checked}
            >
              <Checkbox>{t("companyModels.requestsReconciled")}</Checkbox>
            </Form.Item>
          </>
        )}
        <Form.Item
          name="note"
          label={t("companyModels.evidenceNote")}
          rules={[{ required: true, whitespace: true }]}
        >
          <Input.TextArea maxLength={1000} showCount rows={3} />
        </Form.Item>
        <Button type="primary" htmlType="submit" loading={busy}>
          {t(
            reuse
              ? "companyModels.returnToPool"
              : "companyModels.confirmRetirement",
          )}
        </Button>
      </Form>
    </Drawer>
  );
}
