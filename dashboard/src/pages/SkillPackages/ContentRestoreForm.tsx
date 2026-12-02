import { useState } from "react";
import {
  Alert,
  Button,
  Checkbox,
  ConfigProvider,
  Select,
  Space,
  Typography,
} from "antd";
import { useTranslation } from "react-i18next";
import {
  contentUpdatesApi,
  type ContentHistory,
  type RestoreResult,
} from "../../api/modules/contentUpdates";
import { parseApiError } from "../../utils/apiError";
import { useTheme } from "../../context/ThemeContext";

export default function ContentRestoreForm({
  currentVersion,
  disabled,
  onBusy,
  onRestored,
}: {
  currentVersion: string;
  disabled: boolean;
  onBusy: (phase: "history" | "restore" | null) => void;
  onRestored: (result: RestoreResult) => void;
}) {
  const { t } = useTranslation();
  const { isDark } = useTheme();
  const [opened, setOpened] = useState(false);
  const [history, setHistory] = useState<ContentHistory | null>(null);
  const [selected, setSelected] = useState<string>();
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState("");
  const [phase, setPhase] = useState<"history" | "restore" | null>(null);
  const busy = disabled || phase !== null;
  const setBusy = (next: typeof phase) => {
    setPhase(next);
    onBusy(next);
  };
  const showError = (cause: unknown, fallback: string) => {
    const code = parseApiError(cause)?.code;
    const key = `apiErrors.${code}`;
    setError(code && t(key) !== key ? t(key) : t(fallback));
  };
  const load = async (before?: string) => {
    if (busy) return;
    setOpened(true);
    setBusy("history");
    setError("");
    setConfirmed(false);
    try {
      const result = await contentUpdatesApi.history(before);
      if (result.installed_version !== currentVersion) {
        setHistory(null);
        setSelected(undefined);
        setError(t("contentUpdates.versionChanged"));
        return;
      }
      setHistory({
        ...result,
        releases: before
          ? [...(history?.releases ?? []), ...result.releases]
          : result.releases,
      });
    } catch (cause) {
      showError(cause, "contentUpdates.historyFailed");
    } finally {
      setBusy(null);
    }
  };
  const restore = async () => {
    if (!selected || !confirmed || busy || error) return;
    setBusy("restore");
    setError("");
    try {
      onRestored(await contentUpdatesApi.restore(selected, currentVersion));
    } catch (cause) {
      showError(cause, "contentUpdates.restoreFailed");
      setConfirmed(false);
    } finally {
      setBusy(null);
    }
  };
  const target = history?.releases.find(
    (release) => release.version === selected,
  );
  return (
    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
      <Typography.Title level={5}>
        {t("contentUpdates.restoreTitle")}
      </Typography.Title>
      <Typography.Paragraph>
        {t("contentUpdates.restoreExplanation")}
      </Typography.Paragraph>
      <Button
        disabled={busy}
        loading={phase === "history"}
        onClick={() => void load()}
      >
        {t(
          opened
            ? "contentUpdates.refreshHistory"
            : "contentUpdates.openHistory",
        )}
      </Button>
      {error && <Alert type="error" showIcon message={error} />}
      {history && (
        <>
          {history.releases.length ? (
            <>
              <label htmlFor="company-restore-version">
                {t("contentUpdates.restoreVersion")}
              </label>
              <Select
                id="company-restore-version"
                value={selected}
                disabled={busy}
                style={{ width: "100%" }}
                placeholder={t("contentUpdates.chooseRestoreVersion")}
                options={history.releases.map((release) => ({
                  value: release.version,
                  label: release.version,
                }))}
                onChange={(value) => {
                  setSelected(value);
                  setConfirmed(false);
                }}
              />
              {target && (
                <>
                  <Typography.Paragraph
                    style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}
                  >
                    {target.notes}
                  </Typography.Paragraph>
                  <Typography.Text>
                    {t("contentUpdates.size", {
                      size: (target.size / 1024 / 1024).toFixed(1),
                    })}
                  </Typography.Text>
                  <Checkbox
                    checked={confirmed}
                    disabled={busy || !!error}
                    onChange={(event) => setConfirmed(event.target.checked)}
                  >
                    {t("contentUpdates.restoreConfirm", {
                      from: currentVersion,
                      to: target.version,
                    })}
                  </Checkbox>
                  <ConfigProvider
                    theme={{
                      components: {
                        Button: {
                          colorError: isDark ? "#ff9c99" : "#b42318",
                          colorErrorHover: isDark ? "#ffb3b0" : "#9f2018",
                          colorErrorActive: isDark ? "#ff7875" : "#861b14",
                        },
                      },
                    }}
                  >
                    <Button
                      danger
                      disabled={!confirmed || busy || !!error}
                      loading={phase === "restore"}
                      onClick={() => void restore()}
                    >
                      {t("contentUpdates.restoreAction")}
                    </Button>
                  </ConfigProvider>
                </>
              )}
            </>
          ) : (
            <Typography.Paragraph>
              {t("contentUpdates.noHistory")}
            </Typography.Paragraph>
          )}
          {history.next_before && (
            <Button
              disabled={busy}
              onClick={() => void load(history.next_before ?? undefined)}
            >
              {t("contentUpdates.olderHistory")}
            </Button>
          )}
        </>
      )}
      {phase === "restore" && (
        <Alert type="info" showIcon message={t("contentUpdates.restoring")} />
      )}
    </Space>
  );
}
