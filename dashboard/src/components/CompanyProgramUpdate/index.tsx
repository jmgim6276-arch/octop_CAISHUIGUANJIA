import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Progress, Space } from "antd";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import {
  programUpdatesApi as api,
  type ProgramStatus,
} from "../../api/modules/programUpdates";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import { apiErrorMessage } from "../../utils/apiError";
import styles from "./index.module.less";

const changed = "kxcz-program-status";

function useProgramUpdate(background: boolean, checkOnOpen = false) {
  const { t } = useTranslation();
  const user = useCurrentUser();
  const client = user?.company_auth_mode === "client";
  const [status, setStatus] = useState<ProgramStatus | null>(null);
  const [error, setError] = useState("");
  const [checking, setChecking] = useState(false);
  const [applying, setApplying] = useState(false);
  const publish = useCallback((value: ProgramStatus) => {
    setStatus(value);
    window.dispatchEvent(new CustomEvent(changed, { detail: value }));
  }, []);
  const check = useCallback(async () => {
    setChecking(true);
    setError("");
    try {
      publish(await api.check());
    } catch (err) {
      setError(apiErrorMessage(err, t("programUpdates.checkFailed"), t));
    } finally {
      setChecking(false);
    }
  }, [publish, t]);
  useEffect(() => {
    if (!client) return;
    let active = true;
    const receive = (event: Event) =>
      setStatus((event as CustomEvent<ProgramStatus>).detail);
    window.addEventListener(changed, receive);
    if (!checkOnOpen)
      void api
        .status()
        .then((value) => {
          if (active) setStatus(value);
        })
        .catch(() => {});
    const timer =
      background || checkOnOpen
        ? window.setTimeout(
            () => {
              if (active) void check();
            },
            checkOnOpen ? 0 : 2500,
          )
        : undefined;
    const periodic = background
      ? window.setInterval(
          () => {
            void check();
          },
          6 * 60 * 60 * 1000,
        )
      : undefined;
    return () => {
      active = false;
      window.removeEventListener(changed, receive);
      window.clearTimeout(timer);
      window.clearInterval(periodic);
    };
  }, [client, user?.id, background, check, checkOnOpen]);
  useEffect(() => {
    if (
      !client ||
      !status ||
      (!applying &&
        (!background ||
          !["downloading", "verifying", "applying"].includes(status.phase)))
    )
      return;
    const timer = window.setInterval(() => {
      void api
        .status()
        .then((value) => {
          publish(value);
          if (value.phase === "failed") setApplying(false);
        })
        .catch(() => {});
    }, 2000);
    return () => window.clearInterval(timer);
  }, [client, background, status, publish, applying]);
  const apply = async () => {
    setApplying(true);
    setError("");
    try {
      await api.apply();
    } catch (err) {
      setApplying(false);
      setError(apiErrorMessage(err, t("programUpdates.applyFailed"), t));
    }
  };
  return { status, error, checking, applying, check, apply };
}

export function CompanyProgramUpdatePrompt() {
  const { t } = useTranslation();
  const user = useCurrentUser();
  const { status } = useProgramUpdate(true);
  // The existing update settings belong to the local administrator. Members
  // may share background downloads without receiving a link they cannot open.
  if (user?.role !== "admin" && !user?.permissions?.includes("update"))
    return null;
  if (status?.phase !== "ready" || !status.release) return null;
  return (
    <Alert
      className={styles.reminder}
      type="info"
      showIcon
      message={t("programUpdates.ready", { version: status.release.version })}
      action={
        <Link to="/admin/advanced?tab=updates">
          {t("programUpdates.openSettings")}
        </Link>
      }
    />
  );
}

export default function CompanyProgramUpdatePanel({
  checkOnly = false,
}: {
  checkOnly?: boolean;
}) {
  const { t } = useTranslation();
  const { status, error, checking, applying, check, apply } = useProgramUpdate(
    false,
    checkOnly,
  );
  const downloading =
    status?.phase === "downloading" || status?.phase === "verifying";
  return (
    <section className={styles.panel} aria-label={t("programUpdates.title")}>
      {!checkOnly && <h2>{t("programUpdates.title")}</h2>}
      <p>{t("programUpdates.clientDescription")}</p>
      <p>
        {t("programUpdates.currentVersion", {
          version: status?.current_version || "…",
        })}
      </p>
      {checkOnly && !checking && !error && status?.phase === "idle" && (
        <p role="status">{t("taxDesk.hostNoUpdate")}</p>
      )}
      {error && <Alert type="error" showIcon message={error} />}
      {status?.phase === "failed" && (
        <Alert
          type="warning"
          showIcon
          message={t("programUpdates.downloadFailed")}
        />
      )}
      {downloading && (
        <div role="status" aria-live="polite">
          <p>
            {t(
              status.phase === "verifying"
                ? "programUpdates.verifying"
                : "programUpdates.downloading",
            )}
          </p>
          <Progress
            percent={
              status.size
                ? Math.min(
                    100,
                    Math.floor((status.downloaded / status.size) * 100),
                  )
                : 0
            }
          />
        </div>
      )}
      {status?.phase === "ready" && status.release && (
        <div>
          <h3>
            {t("programUpdates.ready", { version: status.release.version })}
          </h3>
          <p className={styles.notes}>{status.release.notes}</p>
          <p>{t("programUpdates.beforeRestart")}</p>
        </div>
      )}
      {applying && (
        <Alert type="info" showIcon message={t("programUpdates.restarting")} />
      )}
      <Space wrap>
        <Button
          onClick={() => void check()}
          loading={checking}
          disabled={Boolean(downloading || applying)}
        >
          {t("programUpdates.check")}
        </Button>
        {!checkOnly && status?.phase === "ready" && (
          <Button
            className={styles.restartButton}
            type="primary"
            onClick={() => void apply()}
            loading={applying}
            disabled={!status.desktop}
          >
            {t("programUpdates.restart")}
          </Button>
        )}
      </Space>
      {status?.phase === "ready" && !status.desktop && (
        <p>{t("programUpdates.desktopRequired")}</p>
      )}
    </section>
  );
}
