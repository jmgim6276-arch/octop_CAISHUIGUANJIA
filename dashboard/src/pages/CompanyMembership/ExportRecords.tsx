import { useRef, useState } from "react";
import { Alert, Button, Space } from "antd";
import { useTranslation } from "react-i18next";
import { companyMembershipApi } from "../../api/modules/companyMembership";
import { apiErrorMessage } from "../../utils/apiError";
import { isDesktopShell } from "../../utils/desktopChrome";

export default function ExportRecords() {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const pending = useRef(false);
  const download = async () => {
    if (pending.current) return;
    pending.current = true;
    setBusy(true);
    setError("");
    setSaved("");
    try {
      if (isDesktopShell()) {
        const result = await companyMembershipApi.savePersonalRecords();
        setSaved(result.path);
      } else {
        const blob = await companyMembershipApi.exportPersonalRecords();
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = "kxcz-personal-records.zip";
        document.body.appendChild(link);
        try {
          link.click();
        } finally {
          link.remove();
          setTimeout(() => URL.revokeObjectURL(url), 1000);
        }
      }
    } catch (err) {
      setError(apiErrorMessage(err, t("companyMembership.exportFailed"), t));
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };
  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <p>{t("companyMembership.exportRecordsScope")}</p>
      <Button loading={busy} disabled={busy} onClick={() => void download()}>
        {t("companyMembership.exportRecords")}
      </Button>
      {error && <Alert type="error" showIcon message={error} />}
      {saved && (
        <Alert
          type="success"
          showIcon
          message={t("companyMembership.exportSaved")}
          description={
            <span style={{ overflowWrap: "anywhere" }}>{saved}</span>
          }
        />
      )}
    </Space>
  );
}
