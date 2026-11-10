import { useState, useEffect, useRef, type ReactNode } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Alert, Input, Button, Checkbox } from "antd";
import { message } from "@/utils/antdMessage";

import { KeyRound, Lock, User } from "lucide-react";
import { useTranslation } from "react-i18next";
import {
  clearAuthToken,
  setAuthToken,
  setRememberLoginPreference,
} from "../../api";
import {
  authApi,
  type LdapStatus,
  type OauthProviderStatus,
} from "../../api/modules/auth";
import { apiErrorMessage } from "../../utils/apiError";
import { refreshServerLabels } from "../../i18n";
import { applyUserLocale, applyGuestLocale } from "../../utils/locale";
import ProductBrand from "../../components/ProductBrand";
import styles from "./registration.module.less";
import {
  isSsoPopup,
  isSsoPopupMessage,
  notifySsoOpener,
  openSsoPopup,
} from "../../utils/ssoPopup";
import feishuIcon from "../../assets/channels/feishu.svg";
import dingtalkIcon from "../../assets/channels/dingtalk.svg";
import wecomIcon from "../../assets/channels/wecom.svg";
import googleIcon from "../../assets/providers/google.svg";
import CaptchaField, { type CaptchaFieldHandle } from "./CaptchaField";
import ForgotPasswordModal from "./ForgotPasswordModal";
import { type PublicCaptchaConfig } from "./captchaAdapters";

function providerLabel(
  provider: OauthProviderStatus,
  t: (key: string, opts?: Record<string, string>) => string,
): string {
  const name = provider.display_name.trim();
  if (name) return name;
  return t(`login.providerKind.${provider.kind}`, {
    defaultValue: provider.kind,
  });
}

function providerIcon(provider: OauthProviderStatus): ReactNode {
  if (provider.kind === "feishu") {
    return (
      <img src={feishuIcon} alt="" width={18} height={18} draggable={false} />
    );
  }
  if (provider.kind === "dingtalk") {
    return (
      <img src={dingtalkIcon} alt="" width={18} height={18} draggable={false} />
    );
  }
  if (provider.kind === "wecom") {
    return (
      <img src={wecomIcon} alt="" width={18} height={18} draggable={false} />
    );
  }
  const name = provider.display_name.trim().toLowerCase();
  if (
    provider.kind === "oidc" &&
    (name === "google" || name.includes("google"))
  ) {
    return (
      <img src={googleIcon} alt="" width={18} height={18} draggable={false} />
    );
  }
  return <KeyRound size={18} />;
}

export default function LoginPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [registerMode, setRegisterMode] = useState(false);
  const [confirmPassword, setConfirmPassword] = useState("");
  const [contact, setContact] = useState("");
  const [registrationReady, setRegistrationReady] = useState(false);
  const [registrationError, setRegistrationError] = useState("");
  const [registeredExpiry, setRegisteredExpiry] = useState<number | null>(null);
  const [remember, setRemember] = useState(true);
  const [loading, setLoading] = useState(false);
  const [providers, setProviders] = useState<OauthProviderStatus[]>([]);
  const [ldap, setLdap] = useState<LdapStatus | null>(null);
  const [ssoLoadingKind, setSsoLoadingKind] = useState<string | null>(null);
  const [captchaReady, setCaptchaReady] = useState(false);
  const [captchaResetKey, setCaptchaResetKey] = useState(0);
  const [showForgotHelp, setShowForgotHelp] = useState(false);
  const [companyMode, setCompanyMode] = useState<
    "local" | "authority" | "client"
  >("local");
  const [captcha, setCaptcha] = useState<PublicCaptchaConfig>({
    provider: "slider",
  });
  const captchaRef = useRef<CaptchaFieldHandle>(null);
  const loginPending = useRef(false);

  useEffect(() => {
    void applyGuestLocale();
  }, []);

  useEffect(() => {
    let cancelled = false;
    authApi
      .getAuthStatus()
      .then((status) => {
        if (cancelled) return;
        setCompanyMode(status.company_auth_mode ?? "local");
        if (status.setup_required) {
          clearAuthToken();
          navigate("/setup", { replace: true });
          return;
        }
        // Only probe OIDC / captcha after setup is done — otherwise lockdown 503s.
        authApi
          .getOauthStatus()
          .then((next) => {
            if (!cancelled) {
              setProviders(next.providers.filter((item) => item.enabled));
            }
          })
          .catch(() => {});
        authApi
          .getLdapStatus()
          .then((next) => {
            if (!cancelled) setLdap(next);
          })
          .catch(() => {});
        authApi
          .getCaptcha()
          .then((next) => {
            if (!cancelled) setCaptcha(next);
          })
          .catch(() => {
            if (!cancelled) setCaptcha({ provider: "slider" });
          });
      })
      .catch(() => {
        // Backend unreachable — let the user attempt login and show a real
        // error from the request itself; redirecting blindly to /setup
        // would mask the actual problem.
      });
    return () => {
      cancelled = true;
    };
  }, [navigate]);

  useEffect(() => {
    const code = searchParams.get("oidc_error");
    if (!code) return;
    if (notifySsoOpener({ ok: false, error: code })) return;
    message.error(
      t(`login.oidcError.${code}`, {
        defaultValue: t("login.oidcError.generic"),
      }),
    );
    navigate("/login", { replace: true });
  }, [navigate, searchParams, t]);

  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      if (!isSsoPopupMessage(event, window.location.origin) || !event.data.ok) {
        if (
          isSsoPopupMessage(event, window.location.origin) &&
          !event.data.ok
        ) {
          setSsoLoadingKind(null);
          const code = event.data.error || "generic";
          message.error(
            t(`login.oidcError.${code}`, {
              defaultValue: t("login.oidcError.generic"),
            }),
          );
        }
        return;
      }
      if (event.data.access_token) {
        setAuthToken(event.data.access_token, event.data.remember ?? true);
      }
      window.location.replace(event.data.redirect || "/chat");
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [t]);

  const resetCaptcha = () => {
    setCaptchaReady(false);
    setCaptchaResetKey((k) => k + 1);
  };

  const switchRegistration = async () => {
    if (loading) return;
    const next = !registerMode;
    setRegisterMode(next);
    setPassword("");
    setConfirmPassword("");
    setContact("");
    setRegistrationError("");
    setRegisteredExpiry(null);
    setRegistrationReady(false);
    resetCaptcha();
    setLoading(true);
    try {
      const config = next
        ? (await authApi.getRegistration()).captcha
        : await authApi.getCaptcha();
      setCaptcha(config);
      setRegistrationReady(true);
    } catch (err) {
      setRegistrationError(
        apiErrorMessage(err, t("companyAccounts.registrationUnavailable"), t),
      );
    } finally {
      setLoading(false);
    }
  };

  const onSso = async (kind: string) => {
    setSsoLoadingKind(kind);
    setRememberLoginPreference(remember);
    let popup: Window | null = null;
    if (kind !== "oidc") {
      popup = openSsoPopup();
    }
    try {
      const { authorization_url } = await authApi.startOauth(kind, "/chat");
      if (kind === "oidc") {
        window.location.href = authorization_url;
        return;
      }
      if (popup && !popup.closed) {
        popup.location.href = authorization_url;
        const timer = window.setInterval(() => {
          if (!popup || popup.closed) {
            window.clearInterval(timer);
            setSsoLoadingKind((current) => (current === kind ? null : current));
          }
        }, 400);
      } else {
        popup?.close();
        message.error(t("account.ssoPopupBlocked"));
        setSsoLoadingKind(null);
      }
    } catch (err) {
      popup?.close();
      message.error(apiErrorMessage(err, t("login.oidcStartFailed"), t));
      setSsoLoadingKind(null);
    }
  };

  const handleLogin = async () => {
    if (loginPending.current || !username || !password || !captchaReady) return;
    if (registerMode && (!registrationReady || confirmPassword !== password))
      return;
    loginPending.current = true;
    setLoading(true);
    try {
      const token = await captchaRef.current?.getToken();
      if (registerMode) {
        const result = await authApi.register({
          username: username.trim(),
          password,
          contact: contact.trim(),
          ...(token ? { captcha_token: token } : {}),
        });
        setRegisterMode(false);
        setUsername(result.username);
        setRegisteredExpiry(result.expires_at);
        setRegistrationError("");
        setPassword("");
        setConfirmPassword("");
        setContact("");
        resetCaptcha();
        void authApi
          .getCaptcha()
          .then(setCaptcha)
          .catch((err) =>
            setRegistrationError(
              apiErrorMessage(
                err,
                t("companyAccounts.loginCaptchaUnavailable"),
                t,
              ),
            ),
          );
        return;
      }
      let deviceId: string | undefined;
      if (companyMode === "authority") {
        deviceId =
          localStorage.getItem("kxcz:account-portal-device") ??
          crypto.randomUUID();
        localStorage.setItem("kxcz:account-portal-device", deviceId);
      }
      const res = await authApi.login(username, password, token, deviceId);
      setAuthToken(res.access_token, remember);
      await applyUserLocale(res.user.locale);
      void refreshServerLabels(res.user.locale);
      navigate(companyMode === "authority" ? "/company-accounts" : "/chat", {
        replace: true,
      });
    } catch (err) {
      message.error(
        apiErrorMessage(
          err,
          t(
            registerMode
              ? "companyAccounts.registrationFailed"
              : "login.failed",
          ),
          t,
        ),
      );
      resetCaptcha();
    } finally {
      loginPending.current = false;
      setLoading(false);
    }
  };

  if (isSsoPopup() && searchParams.get("oidc_error")) {
    return null;
  }

  return (
    <div
      className={registerMode ? styles.registration : undefined}
      style={{
        minHeight: "100dvh",
        height: registerMode ? "100dvh" : undefined,
        overflowY: registerMode ? "auto" : undefined,
        boxSizing: "border-box",
        display: "flex",
        alignItems: registerMode ? "safe center" : "center",
        justifyContent: "center",
        padding:
          "max(24px, env(safe-area-inset-top, 0px)) max(16px, env(safe-area-inset-right, 0px)) max(24px, env(safe-area-inset-bottom, 0px)) max(16px, env(safe-area-inset-left, 0px))",
        background: "var(--fn-bg-layout)",
        transition: "background var(--fn-transition)",
      }}
    >
      <div
        style={{
          width: "100%",
          maxWidth: 424,
          boxSizing: "border-box",
          padding: "48px 32px 40px",
          background: "var(--fn-bg-elevated)",
          borderRadius: 16,
          boxShadow: "0 8px 32px rgba(0,0,0,0.08)",
          border: "1px solid var(--fn-border-primary)",
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          gap: 20,
          margin: 0,
        }}
      >
        <ProductBrand variant="auth" />

        <h2
          style={{
            fontSize: 20,
            fontWeight: 600,
            color: "var(--fn-text-primary)",
            margin: 0,
            textAlign: "center",
          }}
        >
          {t(
            registerMode
              ? "companyAccounts.registerTitle"
              : companyMode === "authority"
              ? "companyAccounts.consoleTitle"
              : "login.title",
          )}
        </h2>
        {(companyMode === "client" || registerMode) && (
          <p
            style={{
              color: "var(--fn-text-secondary)",
              lineHeight: 1.6,
              margin: 0,
            }}
          >
            {t(
              registerMode
                ? "companyAccounts.trialHint"
                : "companyAccounts.loginHint",
            )}
          </p>
        )}
        {registeredExpiry && (
          <Alert
            type="success"
            role="status"
            message={t("companyAccounts.registered")}
          />
        )}
        {registrationError && (
          <Alert type="error" role="alert" message={registrationError} />
        )}

        <Input
          prefix={
            <User size={16} style={{ color: "var(--fn-text-quaternary)" }} />
          }
          placeholder={t("login.username")}
          aria-label={t("login.username")}
          maxLength={registerMode ? 64 : undefined}
          autoComplete="username"
          size="large"
          value={username}
          disabled={loading}
          onChange={(e) => setUsername(e.target.value)}
          autoFocus
          style={{ borderRadius: 10 }}
        />

        <Input.Password
          prefix={
            <Lock size={16} style={{ color: "var(--fn-text-quaternary)" }} />
          }
          placeholder={t("login.password")}
          aria-label={t("login.password")}
          autoComplete={registerMode ? "new-password" : "current-password"}
          maxLength={registerMode ? 200 : undefined}
          size="large"
          value={password}
          disabled={loading}
          onChange={(e) => setPassword(e.target.value)}
          onPressEnter={handleLogin}
          style={{ borderRadius: 10 }}
        />

        {registerMode && (
          <>
            <p
              style={{
                margin: 0,
                alignSelf: "stretch",
                color: "var(--fn-text-secondary)",
                fontSize: 13,
              }}
            >
              {t("companyAccounts.passwordHint")}
            </p>
            <Input.Password
              size="large"
              placeholder={t("companyAccounts.confirmPassword")}
              aria-label={t("companyAccounts.confirmPassword")}
              autoComplete="new-password"
              maxLength={200}
              value={confirmPassword}
              disabled={loading}
              onChange={(e) => setConfirmPassword(e.target.value)}
              status={
                confirmPassword && confirmPassword !== password
                  ? "error"
                  : undefined
              }
              onPressEnter={handleLogin}
            />
            {confirmPassword && confirmPassword !== password && (
              <p
                role="alert"
                style={{
                  margin: 0,
                  alignSelf: "stretch",
                  color: "var(--ant-color-error-text)",
                }}
              >
                {t("companyAccounts.passwordMismatch")}
              </p>
            )}
            <Input
              size="large"
              placeholder={t("companyAccounts.registrationContact")}
              aria-label={t("companyAccounts.registrationContact")}
              maxLength={200}
              value={contact}
              disabled={loading}
              onChange={(e) => setContact(e.target.value)}
            />
          </>
        )}

        {ldap?.enabled && (
          <p
            style={{
              margin: 0,
              marginTop: -8,
              width: "100%",
              fontSize: 12,
              lineHeight: 1.5,
              color: "var(--fn-text-tertiary)",
              textAlign: "center",
            }}
          >
            {t("login.ldapHint", {
              name: ldap.display_name.trim() || t("adminSso.ldap.kind"),
            })}
          </p>
        )}

        <CaptchaField
          ref={captchaRef}
          config={captcha}
          resetKey={captchaResetKey}
          slideHint={t("login.slideHint")}
          slideVerifiedLabel={t("login.slideVerified")}
          unsupportedLabel={t("login.unsupportedCaptcha")}
          onReadyChange={setCaptchaReady}
        />

        <Button
          type="primary"
          size="large"
          block
          loading={loading}
          onClick={handleLogin}
          disabled={
            !username.trim() ||
            !password ||
            !captchaReady ||
            (registerMode &&
              (!registrationReady ||
                password.length < 8 ||
                password !== confirmPassword))
          }
          style={{ borderRadius: 10, height: 44, fontWeight: 500 }}
        >
          {t(registerMode ? "companyAccounts.registerSubmit" : "login.submit")}
        </Button>

        {loading && companyMode === "client" && !registerMode && (
          <p
            role="status"
            aria-live="polite"
            style={{
              margin: 0,
              width: "100%",
              fontSize: 14,
              lineHeight: 1.6,
              color: "var(--fn-text-secondary)",
            }}
          >
            {t("companyAccounts.preparingWorkspace")}
          </p>
        )}

        {companyMode !== "local" && (
          <Button
            type="link"
            style={{
              whiteSpace: "normal",
              height: "auto",
              padding: "8px 0",
              lineHeight: 1.5,
              width: "100%",
            }}
            onClick={() => void switchRegistration()}
            disabled={loading}
          >
            {t(
              registerMode
                ? "companyAccounts.backToLogin"
                : "companyAccounts.registerLink",
            )}
          </Button>
        )}

        {!registerMode && (
          <div
            style={{
              width: "100%",
              display: "flex",
              flexDirection: "column",
              gap: 8,
            }}
          >
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 12,
                width: "100%",
              }}
            >
              <Checkbox
                checked={remember}
                disabled={loading}
                onChange={(e) => setRemember(e.target.checked)}
                style={{
                  margin: 0,
                  fontSize: 13,
                  color: "var(--fn-text-tertiary)",
                }}
              >
                {t("login.remember")}
              </Checkbox>
              <button
                type="button"
                data-testid="login-forgot-password-toggle"
                disabled={loading}
                onClick={() => setShowForgotHelp(true)}
                style={{
                  margin: 0,
                  padding: 0,
                  border: "none",
                  background: "none",
                  cursor: "pointer",
                  fontSize: 13,
                  lineHeight: 1.5,
                  color: "var(--fn-text-tertiary)",
                  flexShrink: 0,
                }}
              >
                {t("login.forgotPassword", "Forgot password?")}
              </button>
            </div>
            <ForgotPasswordModal
              companyAccount={companyMode === "client"}
              open={showForgotHelp}
              onClose={() => setShowForgotHelp(false)}
            />
          </div>
        )}

        {providers.length > 0 && (
          <>
            <div
              style={{
                width: "100%",
                display: "flex",
                alignItems: "center",
                gap: 12,
                color: "var(--fn-text-tertiary)",
                fontSize: 13,
              }}
            >
              <span
                style={{
                  flex: 1,
                  height: 1,
                  background: "var(--fn-border-primary)",
                }}
              />
              {t("login.or")}
              <span
                style={{
                  flex: 1,
                  height: 1,
                  background: "var(--fn-border-primary)",
                }}
              />
            </div>
            {providers.map((provider) => (
              <Button
                key={provider.kind}
                size="large"
                block
                icon={providerIcon(provider)}
                loading={ssoLoadingKind === provider.kind}
                onClick={() => void onSso(provider.kind)}
                style={{ borderRadius: 10, height: 44, fontWeight: 500 }}
              >
                {t("login.oidcWith", { name: providerLabel(provider, t) })}
              </Button>
            ))}
          </>
        )}
      </div>
    </div>
  );
}
