import { useEffect, useState } from "react";
import { Alert, Button, Space } from "antd";
import { useTranslation } from "react-i18next";
import {
  companyModelsApi,
  type ClientModelStatus,
} from "../../../api/modules/companyModels";

export default function CompanyModelNotice({
  modelRef,
  scope,
  busy,
  onSelect,
}: {
  modelRef: string | null;
  scope: string;
  busy: boolean;
  onSelect: (model: string) => void;
}) {
  const { t } = useTranslation();
  const [status, setStatus] = useState<ClientModelStatus | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let cancelled = false;
    let requestId = 0;
    setStatus(null);
    setFailed(false);
    const load = async () => {
      const id = ++requestId;
      try {
        const next = await companyModelsApi.clientStatus();
        if (!cancelled && id === requestId) {
          setStatus(next);
          setFailed(false);
        }
      } catch {
        if (!cancelled && id === requestId) setFailed(true);
      }
    };
    void load();
    window.addEventListener("focus", load);
    return () => {
      cancelled = true;
      window.removeEventListener("focus", load);
    };
  }, [modelRef, scope]);
  if (modelRef && !modelRef.startsWith("kxcz-company/")) return null;
  if (failed || (status && status.status !== "ready"))
    return (
      <Alert
        type="warning"
        showIcon
        message={t("companyModels.serviceUnavailable")}
        description={t("companyModels.personalStillAvailable")}
      />
    );
  if (!status?.configuration || !modelRef) return null;
  const catalog = status.configuration.catalog;
  const selected = catalog.models.find(
    (m) => "kxcz-company/" + m.id === modelRef,
  );
  if (selected?.enabled) return null;
  const replacement = catalog.models.find(
    (m) =>
      m.id === (selected?.replacement || catalog.default_model) && m.enabled,
  );
  return (
    <Alert
      type="warning"
      showIcon
      message={t("companyModels.retiredTitle", {
        model: selected?.name || modelRef.split("/").slice(1).join("/"),
      })}
      description={
        <Space direction="vertical">
          <span>
            {t(
              replacement
                ? "companyModels.replacementHint"
                : "companyModels.chooseReplacement",
              { model: replacement?.name },
            )}
          </span>
          {replacement && (
            <Button
              disabled={busy}
              onClick={() => onSelect("kxcz-company/" + replacement.id)}
            >
              {t("companyModels.confirmReplacement", {
                model: replacement.name,
              })}
            </Button>
          )}
        </Space>
      }
    />
  );
}
