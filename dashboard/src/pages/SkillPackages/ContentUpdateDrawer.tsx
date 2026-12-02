import { useState } from "react";
import {
  Alert,
  Button,
  ConfigProvider,
  Drawer,
  Space,
  Spin,
  Typography,
} from "antd";
import { RefreshCw } from "lucide-react";
import { useTranslation } from "react-i18next";
import {
  contentUpdatesApi,
  type UpdateStatus,
} from "../../api/modules/contentUpdates";
import { parseApiError } from "../../utils/apiError";
import ContentRestoreForm from "./ContentRestoreForm";

export default function ContentUpdateDrawer({
  onInstalled,
}: {
  onInstalled: () => void;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState<UpdateStatus | null>(null);
  const [busy, setBusy] = useState<
    "check" | "install" | "history" | "restore" | null
  >(null);
  const [error, setError] = useState("");
  const [result, setResult] = useState<string | null>(null);
  const showError = (cause: unknown, fallback: string) => {
    const code = parseApiError(cause)?.code;
    const key = `apiErrors.${code}`;
    setError(code && t(key) !== key ? t(key) : t(fallback));
  };
  const check = async () => {
    setBusy("check");
    setError("");
    setResult(null);
    try {
      setStatus(await contentUpdatesApi.check());
    } catch (cause) {
      showError(cause, "contentUpdates.checkFailed");
    } finally {
      setBusy(null);
    }
  };
  const install = async () => {
    if (!status?.latest || busy) return;
    setBusy("install");
    setError("");
    setResult(null);
    try {
      const installed = await contentUpdatesApi.install(status.latest.version);
      setStatus({
        ...status,
        installed_version: installed.version,
        receipt_pending: installed.receipt_pending,
      });
      setResult(
        t("contentUpdates.installed", {
          version: installed.version,
          count: installed.personal_copies,
        }),
      );
      window.dispatchEvent(new Event("company-content:installed"));
      onInstalled();
    } catch (cause) {
      showError(cause, "contentUpdates.installFailed");
    } finally {
      setBusy(null);
    }
  };
  const offered = status?.latest;
  const current = status?.installed_version;
  const canInstall =
    offered &&
    (!current ||
      offered.version.localeCompare(current, undefined, { numeric: true }) > 0);
  return (
    <>
      <Button
        disabled={!!busy}
        icon={<RefreshCw size={14} />}
        onClick={() => {
          setOpen(true);
          void check();
        }}
      >
        {t("contentUpdates.title")}
      </Button>
      <Drawer
        title={t("contentUpdates.title")}
        open={open}
        width={480}
        onClose={() => setOpen(false)}
        maskClosable={!busy}
        closable={!busy}
        keyboard={!busy}
        footer={
          <Space wrap>
            <Button disabled={!!busy} onClick={() => void check()}>
              {t("contentUpdates.check")}
            </Button>
            <ConfigProvider
              theme={{
                components: {
                  Button: {
                    colorPrimary: "#b73558",
                    colorPrimaryHover: "#a82b4d",
                    colorPrimaryActive: "#912140",
                  },
                },
              }}
            >
              <Button
                type="primary"
                disabled={
                  !canInstall || (!!busy && busy !== "install") || !!error
                }
                loading={busy === "install"}
                onClick={() => void install()}
              >
                {t(
                  status?.installed_version
                    ? "contentUpdates.update"
                    : "contentUpdates.install",
                )}
              </Button>
            </ConfigProvider>
          </Space>
        }
      >
        <Space direction="vertical" size="large" style={{ width: "100%" }}>
          <Typography.Paragraph>
            {t("contentUpdates.explanation")}
          </Typography.Paragraph>
          {busy === "check" && (
            <Spin tip={t("contentUpdates.checking")}>
              <div style={{ minHeight: 80 }} />
            </Spin>
          )}
          {error && <Alert type="error" showIcon message={error} />}
          {result && <Alert type="success" showIcon message={result} />}
          {busy === "install" && (
            <Alert
              type="info"
              showIcon
              message={t("contentUpdates.installing")}
            />
          )}
          {status && (
            <div>
              <Typography.Paragraph>
                {t("contentUpdates.current", {
                  version:
                    status.installed_version ??
                    t("contentUpdates.notInstalled"),
                })}
              </Typography.Paragraph>
              {offered ? (
                <>
                  <Typography.Title level={5}>
                    {t("contentUpdates.available", {
                      version: offered.version,
                    })}
                  </Typography.Title>
                  <Typography.Paragraph
                    style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}
                  >
                    {offered.notes}
                  </Typography.Paragraph>
                  <Typography.Text>
                    {t("contentUpdates.size", {
                      size: (offered.size / 1024 / 1024).toFixed(1),
                    })}
                  </Typography.Text>
                  {!canInstall && (
                    <Typography.Paragraph>
                      {t("contentUpdates.upToDate")}
                    </Typography.Paragraph>
                  )}
                </>
              ) : (
                <Typography.Paragraph>
                  {t("contentUpdates.noRelease")}
                </Typography.Paragraph>
              )}
              {status.receipt_pending && (
                <Alert
                  type="info"
                  showIcon
                  message={t("contentUpdates.receiptPending")}
                />
              )}
            </div>
          )}
          {status?.installed_version && (
            <ContentRestoreForm
              key={status.installed_version}
              currentVersion={status.installed_version}
              disabled={!!busy || !!error}
              onBusy={setBusy}
              onRestored={(restored) => {
                setStatus({
                  ...status,
                  installed_version: restored.version,
                  receipt_pending: restored.receipt_pending,
                });
                setResult(
                  t("contentUpdates.restored", {
                    version: restored.version,
                    count: restored.personal_copies,
                    experts: restored.retained_experts,
                  }),
                );
                window.dispatchEvent(new Event("company-content:installed"));
                onInstalled();
              }}
            />
          )}
        </Space>
      </Drawer>
    </>
  );
}
