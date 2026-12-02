import { useEffect, useState } from "react";
import { Alert, Button, Checkbox, Form, Input } from "antd";
import { useTranslation } from "react-i18next";
import { companyModelsApi as api } from "../../api/modules/companyModels";
import { apiErrorMessage } from "../../utils/apiError";

export default function IssuanceRecovery({
  keyId,
  onBusy,
  disabled,
}: {
  keyId: string;
  disabled: boolean;
  onBusy: (busy: boolean) => void;
}) {
  const { t } = useTranslation();
  const [pending, setPending] = useState<
    { request_id: string; started_at: number }[]
  >([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    setPending([]);
    setError("");
    api
      .pendingIssuance(keyId)
      .then((rows) => {
        if (active) setPending(rows);
      })
      .catch((err) => {
        if (active)
          setError(apiErrorMessage(err, t("companyModels.loadFailed"), t));
      });
    return () => {
      active = false;
    };
  }, [keyId, attempt, t]);
  if (!pending.length && !error) return null;
  return (
    <section>
      {error && (
        <Alert
          type="error"
          message={error}
          action={
            <Button
              disabled={busy || disabled}
              onClick={() => setAttempt((n) => n + 1)}
            >
              {t("companyModels.refresh")}
            </Button>
          }
        />
      )}
      {!!pending.length && (
        <>
          <Alert
            type="warning"
            showIcon
            message={t("companyModels.interruptedHint", {
              count: pending.length,
            })}
          />
          <Form
            layout="vertical"
            disabled={busy || disabled}
            onFinish={async (values) => {
              setBusy(true);
              onBusy(true);
              setError("");
              try {
                await api.reconcileIssuance(keyId, {
                  request_ids: pending.map((row) => row.request_id),
                  latest_possible_expiry: Math.floor(
                    Date.parse(values.expiry) / 1000,
                  ),
                  workers_stopped: values.workers,
                  upstream_stopped: values.upstream,
                  note: values.note.trim(),
                });
                setPending([]);
              } catch (err) {
                setError(
                  apiErrorMessage(err, t("companyModels.saveFailed"), t),
                );
              } finally {
                setBusy(false);
                onBusy(false);
              }
            }}
          >
            <Form.Item
              name="expiry"
              label={t("companyModels.interruptedExpiry")}
              rules={[{ required: true }]}
            >
              <Input type="datetime-local" step={1} />
            </Form.Item>
            <Form.Item
              name="workers"
              valuePropName="checked"
              rules={[
                {
                  validator: async (_, value) => {
                    if (!value)
                      throw new Error(t("companyModels.confirmEvidence"));
                  },
                },
              ]}
            >
              <Checkbox>{t("companyModels.issuingWorkersStopped")}</Checkbox>
            </Form.Item>
            <Form.Item
              name="upstream"
              valuePropName="checked"
              rules={[
                {
                  validator: async (_, value) => {
                    if (!value)
                      throw new Error(t("companyModels.confirmEvidence"));
                  },
                },
              ]}
            >
              <Checkbox>{t("companyModels.upstreamStopped")}</Checkbox>
            </Form.Item>
            <Form.Item
              name="note"
              label={t("companyModels.evidenceNote")}
              rules={[{ required: true, min: 20, whitespace: true }]}
            >
              <Input.TextArea maxLength={2000} rows={3} />
            </Form.Item>
            <Button htmlType="submit" loading={busy}>
              {t("companyModels.reconcileInterrupted")}
            </Button>
          </Form>
        </>
      )}
    </section>
  );
}
