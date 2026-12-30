import { useRef, useState } from "react";
import { Alert, Button, Descriptions, Modal, Skeleton } from "antd";
import { useTranslation } from "react-i18next";
import {
  companyModelsApi as api,
  type QuotaLimits,
  type QuotaResult,
} from "../../api/modules/companyModels";
import { useServerTimezone } from "../../hooks/useServerTimezone";
import { formatServerDateTime } from "../../utils/formatMessageTime";
import styles from "./index.module.less";

function Limits({
  scope,
  limits,
}: {
  scope: "account" | "workspace";
  limits: QuotaLimits | null;
}) {
  const { t } = useTranslation();
  const unlimited = t("companyModels.quota.unlimited");
  const unset = t("companyModels.quota.unset");
  return (
    <section>
      <h3>{t(`companyModels.quota.${scope}`)}</h3>
      {!limits ? (
        <p>{t(`companyModels.quota.${scope}Missing`)}</p>
      ) : (
        <Descriptions column={1} size="small" colon={false}>
          <Descriptions.Item label={t("companyModels.quota.requests")}>
            {limits.request_limit === null
              ? unlimited
              : t("companyModels.quota.period", {
                  value: limits.request_limit.toLocaleString(),
                  seconds: limits.request_limit_period,
                })}
          </Descriptions.Item>
          <Descriptions.Item
            label={t(
              `companyModels.quota.${limits.usage_limit_field ?? "usage"}`,
            )}
          >
            {limits.usage_limit === null
              ? unlimited
              : t("companyModels.quota.period", {
                  value: limits.usage_limit.toLocaleString(),
                  seconds: limits.usage_limit_period,
                })}
          </Descriptions.Item>
          <Descriptions.Item label={t("companyModels.quota.queue")}>
            {limits.async_user_queue_limit?.toLocaleString() ?? unset}
          </Descriptions.Item>
          <Descriptions.Item label={t("companyModels.quota.concurrent")}>
            {limits.async_user_concurrency_limit?.toLocaleString() ?? unset}
          </Descriptions.Item>
        </Descriptions>
      )}
    </section>
  );
}

export default function ModelQuotas({ model }: { model: string }) {
  const { t } = useTranslation();
  const zone = useServerTimezone();
  const [open, setOpen] = useState(false);
  const [result, setResult] = useState<QuotaResult | null>(null);
  const request = useRef(0);
  const load = async () => {
    const current = ++request.current;
    setOpen(true);
    setResult(null);
    try {
      const data = await api.quotas(model);
      if (current === request.current) setResult(data);
    } catch {
      if (current === request.current)
        setResult({ status: "unavailable", snapshot: null, checked_at: null });
    }
  };
  const close = () => {
    request.current++;
    setOpen(false);
  };
  return (
    <>
      <Button onClick={() => void load()}>
        {t("companyModels.quota.view")}
      </Button>
      <Modal
        title={
          <span className={styles.quotaTitle}>
            {t("companyModels.quota.title", { model })}
          </span>
        }
        open={open}
        width={720}
        onCancel={close}
        footer={[
          <Button key="close" onClick={close}>
            {t("companyModels.quota.close")}
          </Button>,
          <Button
            key="refresh"
            type="primary"
            loading={!result}
            onClick={() => void load()}
          >
            {t("companyModels.refresh")}
          </Button>,
        ]}
      >
        <div className={styles.quota} aria-live="polite" aria-busy={!result}>
          {!result ? (
            <Skeleton active />
          ) : result.status === "ok" && result.snapshot && result.checked_at ? (
            <>
              <p>
                {t("companyModels.quota.checked", {
                  workspace: result.snapshot.workspace_id,
                  date: formatServerDateTime(result.checked_at, zone),
                })}
              </p>
              <div className={styles.fields}>
                <Limits scope="account" limits={result.snapshot.model_limit} />
                <Limits
                  scope="workspace"
                  limits={result.snapshot.workspace_limit}
                />
              </div>
              <p>{t("companyModels.quota.hint")}</p>
            </>
          ) : (
            <Alert
              type={result.status === "empty" ? "info" : "warning"}
              showIcon
              message={t(
                `companyModels.quota.${
                  result.status === "ok" ? "unavailable" : result.status
                }`,
              )}
            />
          )}
        </div>
      </Modal>
    </>
  );
}
