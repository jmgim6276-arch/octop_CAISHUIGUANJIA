import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { RefreshCw, X } from "lucide-react";
import { useTranslation } from "react-i18next";
import { contentUpdatesApi } from "../../api/modules/contentUpdates";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import styles from "./index.module.less";

export default function CompanyContentUpdatePrompt() {
  const { t } = useTranslation();
  const user = useCurrentUser();
  const userId = user?.id;
  const client = user?.company_auth_mode === "client";
  const [version, setVersion] = useState<string | null>(null);
  const dismissalKey = `kxcz:content-update-dismissed:${userId}`;

  useEffect(() => {
    setVersion(null);
    if (!client || userId === undefined) return;
    let active = true;
    const onInstalled = () => {
      active = false;
      setVersion(null);
    };
    window.addEventListener("company-content:installed", onInstalled);
    void contentUpdatesApi
      .check()
      .then(({ latest, installed_version: installed }) => {
        if (!active || !latest) return;
        if (
          installed &&
          latest.version.localeCompare(installed, undefined, {
            numeric: true,
          }) <= 0
        )
          return;
        try {
          if (sessionStorage.getItem(dismissalKey) === latest.version) return;
        } catch {
          // Storage can be disabled; the reminder still works for this visit.
        }
        setVersion(latest.version);
      })
      .catch(() => {
        // A background check must not interrupt work. The drawer supports retry.
      });
    return () => {
      active = false;
      window.removeEventListener("company-content:installed", onInstalled);
    };
  }, [client, userId, dismissalKey]);

  if (!client || !version) return null;
  const dismiss = () => {
    try {
      sessionStorage.setItem(dismissalKey, version);
    } catch {
      // Keep dismissal usable even without session storage.
    }
    setVersion(null);
  };

  return (
    <div className={styles.banner}>
      <div className={styles.message} role="status" aria-live="polite">
        <RefreshCw size={18} aria-hidden="true" />
        <span>{t("contentUpdates.reminder", { version })}</span>
      </div>
      <div className={styles.actions}>
        <Link className={styles.link} to="/skill-packages" onClick={dismiss}>
          {t("contentUpdates.goToPackages")}
        </Link>
        <button
          className={styles.dismiss}
          type="button"
          onClick={dismiss}
          aria-label={t("contentUpdates.dismissReminder")}
        >
          <X size={18} aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}
