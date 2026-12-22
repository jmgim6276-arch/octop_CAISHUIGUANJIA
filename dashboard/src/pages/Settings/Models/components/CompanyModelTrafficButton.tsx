import { useRef, useState } from "react";
import { Alert, Button, Descriptions, Modal, Skeleton, Typography } from "antd";
import { useTranslation } from "react-i18next";
import {
  companyModelsApi,
  type CompanyModelTraffic,
} from "../../../../api/modules/companyModels";
import { useServerTimezone } from "../../../../hooks/useServerTimezone";
import { formatServerDateTime } from "../../../../utils/formatMessageTime";

const labels = {
  company_model_waiting: "waiting",
  company_model_429_total: "http429",
  company_model_stream_throttles_total: "stream",
  company_model_queued_total: "queued",
  company_model_queue_rejected_total: "rejected",
  company_model_retries_total: "retries",
  company_model_recovered_total: "recovered",
  company_model_switches_total: "switches",
} satisfies Record<keyof CompanyModelTraffic, string>;
const fields = Object.keys(labels) as (keyof CompanyModelTraffic)[];

/** Process-local counters only. Never present these as an account-wide quota. */
export default function CompanyModelTrafficButton() {
  const { t } = useTranslation();
  const zone = useServerTimezone();
  const [open, setOpen] = useState(false);
  const [snapshot, setSnapshot] = useState<{
    counts: CompanyModelTraffic;
    checkedAt: number;
  } | null>();
  const request = useRef(0);
  const close = () => {
    request.current++;
    setOpen(false);
  };
  const load = async () => {
    const current = ++request.current;
    setOpen(true);
    setSnapshot(undefined);
    try {
      const counts = await companyModelsApi.traffic();
      if (request.current !== current) return;
      // Older services expose other metrics only. Missing counters aren't zero.
      const valid = fields.every(
        (key) => Number.isSafeInteger(counts?.[key]) && counts[key] >= 0,
      );
      setSnapshot(valid ? { counts, checkedAt: Date.now() / 1000 } : null);
    } catch {
      if (request.current === current) setSnapshot(null);
    }
  };
  return (
    <>
      <Button onClick={load}>{t("companyModels.traffic.view")}</Button>
      <Modal
        title={t("companyModels.traffic.title")}
        open={open}
        onCancel={close}
        onOk={load}
        confirmLoading={snapshot === undefined}
        okText={t("common.refresh")}
        cancelText={t("companyModels.quota.close")}
      >
        <Typography.Paragraph type="secondary">
          {t("companyModels.traffic.scope")}
        </Typography.Paragraph>
        <div aria-live="polite" aria-busy={snapshot === undefined}>
          {snapshot === undefined ? (
            <Skeleton active />
          ) : snapshot === null ? (
            <Alert
              type="warning"
              showIcon
              message={t("companyModels.traffic.unavailable")}
            />
          ) : (
            <>
              <Descriptions
                column={1}
                size="small"
                colon={false}
                styles={{
                  label: { flex: 1 },
                  content: {
                    fontVariantNumeric: "tabular-nums",
                    fontWeight: 600,
                  },
                }}
              >
                {fields.map((key) => (
                  <Descriptions.Item
                    key={key}
                    label={t(`companyModels.traffic.${labels[key]}`)}
                  >
                    {snapshot.counts[key].toLocaleString()}
                  </Descriptions.Item>
                ))}
              </Descriptions>
              <Typography.Text type="secondary">
                {t("companyModels.traffic.checked", {
                  date: formatServerDateTime(snapshot.checkedAt, zone),
                })}
              </Typography.Text>
            </>
          )}
        </div>
      </Modal>
    </>
  );
}
