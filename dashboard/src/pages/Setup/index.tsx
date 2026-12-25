import { CUSTOMER_ZH_ONLY } from "../../utils/localePrefs";
import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Segmented, Steps, Typography } from "antd";
import { Lock, UserCog, Cpu, CheckCircle, Wand2 } from "lucide-react";
import { useTranslation } from "react-i18next";
import { ensureLocaleBundle } from "../../i18n";
import { storeUiLocale, type UiLocale } from "../../utils/locale";

import { authApi } from "../../api/modules/auth";
import { preferencesApi } from "../../api/modules/preferences";
import BootOfflinePanel from "../../components/BootOfflinePanel";
import ProductBrand from "../../components/ProductBrand";
import PasswordStep from "./steps/PasswordStep";
import AdminStep from "./steps/AdminStep";
import ModelChoiceStep from "./steps/ModelChoiceStep";
import FinishStep from "./steps/FinishStep";
import type { ProviderDraft } from "./wizardClient";
import {
  wizardApi,
  wizardSession,
  STEP_PASSWORD,
  STEP_ADMIN,
  STEP_MODEL,
  STEP_FINISH,
} from "./wizardClient";
import styles from "./setup.module.less";

const { Text } = Typography;

export default function SetupPage() {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const [checking, setChecking] = useState(true);
  const [offline, setOffline] = useState(false);
  const [statusRetryKey, setStatusRetryKey] = useState(0);
  const [passwordRequired, setPasswordRequired] = useState(true);
  const [current, setCurrentRaw] = useState<number>(STEP_PASSWORD);
  const [adminCreds, setAdminCreds] = useState<{
    username: string;
    password: string;
  } | null>(null);
  const [providerDraft, setProviderDraft] = useState<ProviderDraft | null>(
    null,
  );
  const [companyModelId, setCompanyModelId] = useState<string | null>(null);

  const goToStep = useCallback((step: number) => {
    setCurrentRaw(step);
    wizardSession.saveStep(step);
  }, []);

  const ensureWizardToken = useCallback(async () => {
    const token = wizardSession.loadToken();
    if (token) {
      try {
        const { valid } = await wizardApi.validateToken(token);
        if (valid) return token;
      } catch {
        /* fall through */
      }
    }
    const r = await wizardApi.begin();
    wizardSession.saveToken(r.wizard_token);
    return r.wizard_token;
  }, []);

  useEffect(() => {
    let cancelled = false;
    setOffline(false);
    setChecking(true);
    authApi
      .getAuthStatus()
      .then(async (status) => {
        if (cancelled) return;
        if (!status.setup_required) {
          wizardSession.clearAll();
          navigate("/login", { replace: true });
          return;
        }

        setPasswordRequired(status.wizard_password_required);

        const savedStep = wizardSession.loadStep();
        const draft = wizardSession.loadDraft();
        if (draft.provider) {
          setProviderDraft(draft.provider);
        }

        const token = wizardSession.loadToken();
        if (token) {
          try {
            const { valid } = await wizardApi.validateToken(token);
            if (cancelled) return;
            if (valid) {
              if (!status.database_bound) {
                await wizardApi.applyDatabase({ driver: "sqlite" });
                if (cancelled) return;
              }
              if (
                savedStep !== null &&
                savedStep >= STEP_ADMIN &&
                savedStep <= STEP_MODEL
              ) {
                goToStep(savedStep);
              } else {
                goToStep(STEP_ADMIN);
              }
              setChecking(false);
              return;
            }
          } catch {
            if (!cancelled) {
              setOffline(true);
              setChecking(false);
            }
            return;
          }
        }

        // No valid wizard token yet.
        if (status.wizard_password_required) {
          goToStep(STEP_PASSWORD);
        } else {
          await ensureWizardToken();
          if (cancelled) return;
          if (!status.database_bound) {
            await wizardApi.applyDatabase({ driver: "sqlite" });
          }
          if (!cancelled) goToStep(STEP_ADMIN);
        }
        if (!cancelled) setChecking(false);
      })
      .catch((err) => {
        if (cancelled) return;
        void err;
        setOffline(true);
        setChecking(false);
      });
    return () => {
      cancelled = true;
    };
  }, [navigate, goToStep, ensureWizardToken, statusRetryKey]);

  const handlePasswordVerified = async () => {
    try {
      const status = await authApi.getAuthStatus();
      if (!status.database_bound) {
        await wizardApi.applyDatabase({ driver: "sqlite" });
      }
      goToStep(STEP_ADMIN);
    } catch {
      setOffline(true);
    }
  };

  const handleBackFromAdmin = () => {
    setAdminCreds(null);
    setProviderDraft(null);
    wizardSession.saveDraft({});
    wizardSession.clearToken();
    goToStep(STEP_PASSWORD);
  };

  if (offline) {
    return (
      <BootOfflinePanel
        onRetry={() => {
          setStatusRetryKey((k) => k + 1);
        }}
      />
    );
  }

  if (checking) {
    return (
      <div
        style={{
          height: "100dvh",
          boxSizing: "border-box",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          padding:
            "env(safe-area-inset-top, 0px) env(safe-area-inset-right, 0px) env(safe-area-inset-bottom, 0px) env(safe-area-inset-left, 0px)",
          background: "var(--fn-bg-layout)",
        }}
      >
        <Text type="secondary">Checking setup status…</Text>
      </div>
    );
  }

  const isModelStep = current === STEP_MODEL;
  const currentLang = i18n.language?.startsWith("zh") ? "zh" : "en";

  const handleLanguageChange = (lang: string) => {
    const locale: UiLocale = lang.startsWith("zh") ? "zh" : "en";
    storeUiLocale(locale);
    void ensureLocaleBundle(locale).then(() => i18n.changeLanguage(locale));
    const setupJwt = wizardSession.loadSetupJwt();
    if (setupJwt) {
      void preferencesApi.setLocale(locale).catch(() => {
        /* best-effort */
      });
    }
  };

  const stepItems = passwordRequired
    ? [
        { title: t("wizard.steps.password"), icon: <Lock size={22} /> },
        { title: t("wizard.steps.admin"), icon: <UserCog size={22} /> },
        { title: t("wizard.steps.model"), icon: <Cpu size={22} /> },
        { title: t("common.done"), icon: <CheckCircle size={22} /> },
      ]
    : [
        { title: t("wizard.steps.admin"), icon: <UserCog size={22} /> },
        { title: t("wizard.steps.model"), icon: <Cpu size={22} /> },
        { title: t("common.done"), icon: <CheckCircle size={22} /> },
      ];

  const stepIndex = (() => {
    const offset = passwordRequired ? 1 : 0;
    if (current === STEP_PASSWORD) return 0;
    if (current === STEP_ADMIN) return offset;
    if (current === STEP_MODEL) return offset + 1;
    return offset + 2;
  })();

  return (
    <div className={styles.wizardShell}>
      <div
        className={`${styles.wizardCard} ${
          isModelStep ? styles.wizardCardWide : styles.wizardCardNarrow
        }`}
      >
        <div className={styles.wizardHeader}>
          <div className={styles.wizardHeaderTop}>
            <div className={styles.wizardHeaderBrand}>
              <ProductBrand />
              <div className={styles.wizardHeaderBrandText}>
                <Text type="secondary" className={styles.wizardHeaderSubtitle}>
                  <Wand2 size={11} /> {t("wizard.title")}
                </Text>
              </div>
            </div>
            {!CUSTOMER_ZH_ONLY && (
              <Segmented
                className={styles.wizardHeaderLang}
                size="small"
                value={currentLang}
                options={[
                  { label: t("account.langZh"), value: "zh" },
                  { label: t("account.langEn"), value: "en" },
                ]}
                onChange={handleLanguageChange}
              />
            )}
          </div>
          <Steps
            className={styles.wizardHeaderSteps}
            current={stepIndex}
            labelPlacement="vertical"
            responsive={false}
            items={stepItems}
          />
        </div>

        <div
          className={`${styles.wizardBody} ${
            isModelStep ? styles.wizardBodyFlush : ""
          }`}
        >
          {current === STEP_PASSWORD && passwordRequired && (
            <PasswordStep onVerified={() => void handlePasswordVerified()} />
          )}
          {current === STEP_ADMIN && (
            <AdminStep
              createdCreds={adminCreds}
              onBack={passwordRequired ? handleBackFromAdmin : undefined}
              onCreated={(creds) => {
                setAdminCreds(creds);
                wizardSession.saveDraft({ adminUsername: creds.username });
                goToStep(STEP_MODEL);
              }}
            />
          )}
          {current === STEP_MODEL && (
            <ModelChoiceStep
              onBack={() => goToStep(STEP_ADMIN)}
              onSkip={() => {
                setProviderDraft(null);
                setCompanyModelId(null);
                wizardSession.saveDraft({});
                goToStep(STEP_FINISH);
              }}
              onContinue={(draft) => {
                setProviderDraft(draft);
                setCompanyModelId(null);
                goToStep(STEP_FINISH);
              }}
              onCompanyContinue={(modelId) => {
                setProviderDraft(null);
                setCompanyModelId(modelId);
                goToStep(STEP_FINISH);
              }}
            />
          )}
          {current === STEP_FINISH && adminCreds && (
            <FinishStep
              adminCreds={adminCreds}
              providerDraft={providerDraft}
              companyModelId={companyModelId}
            />
          )}
        </div>
      </div>
    </div>
  );
}
