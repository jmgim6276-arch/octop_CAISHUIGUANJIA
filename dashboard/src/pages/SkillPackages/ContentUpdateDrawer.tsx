import { useEffect, useState } from "react";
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
  type ContentChanges,
  type UpdateStatus,
} from "../../api/modules/contentUpdates";
import {
  checkContent,
  invalidateContentCheck,
  isContentUpgrade,
  loadContentChanges,
} from "../../hooks/companyContent";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import { parseApiError } from "../../utils/apiError";
import ContentChangeList from "./ContentChangeList";
import ContentRestoreForm from "./ContentRestoreForm";

export default function ContentUpdateDrawer({
  onInstalled,
  onChanges,
}: {
  onInstalled?: () => void;
  onChanges?: (changes: ContentChanges | null) => void;
}) {
  const { t } = useTranslation();
  const user = useCurrentUser();
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState<UpdateStatus | null>(null);
  const [changes, setChanges] = useState<ContentChanges | null>();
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
  // Load badges without opening the drawer. Opening it takes over this
  // request and ignores any late result from the background subscription.
  useEffect(() => {
    if (open || !onChanges) return;
    let active = true;
    const invalidate = () => {
      active = false;
      onChanges(null);
    };
    window.addEventListener("company-content:installed", invalidate);
    void checkContent(user)
      .then(loadContentChanges)
      .then((result) => {
        if (active) onChanges(result);
      })
      .catch(() => {
        if (active) onChanges(null);
      });
    return () => {
      active = false;
      window.removeEventListener("company-content:installed", invalidate);
    };
  }, [open, onChanges, user]);

  // Restoring changes the baseline just like checking a different release.
  // Keep the success message and discard late previews from the previous pair.
  useEffect(() => {
    if (!open || !status || !isContentUpgrade(status)) return;
    let active = true;
    void loadContentChanges(status).then((details) => {
      if (!active) return;
      setChanges(details);
      onChanges?.(details);
    });
    return () => {
      active = false;
    };
  }, [open, status, onChanges]);

  const check = async (refresh = false) => {
    setBusy("check");
    setError("");
    setResult(null);
    setStatus(null);
    setChanges(undefined);
    onChanges?.(null);
    try {
      setStatus(await checkContent(user, refresh));
    } catch (cause) {
      showError(cause, "contentUpdates.checkFailed");
    } finally {
      setBusy(null);
    }
  };
  const installedContent = () => {
    invalidateContentCheck(user);
    setChanges(undefined);
    onChanges?.(null);
    window.dispatchEvent(new Event("company-content:installed"));
    onInstalled?.();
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
      installedContent();
    } catch (cause) {
      showError(cause, "contentUpdates.installFailed");
    } finally {
      setBusy(null);
    }
  };
  const offered = status?.latest;
  const canInstall = isContentUpgrade(status);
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
            <Button disabled={!!busy} onClick={() => void check(true)}>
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
          {canInstall && (
            <section>
              <Typography.Title level={5}>
                {t("contentUpdates.details")}
              </Typography.Title>
              {changes === undefined ? (
                <Spin size="small" />
              ) : changes ? (
                <ContentChangeList items={changes.items} />
              ) : (
                <Typography.Text type="secondary">
                  {t("contentUpdates.detailsUnavailable")}
                </Typography.Text>
              )}
            </section>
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
                installedContent();
              }}
            />
          )}
        </Space>
      </Drawer>
    </>
  );
}
