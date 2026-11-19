import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Checkbox, Form, Input, Space } from "antd";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { authApi } from "../../api/modules/auth";
import { clearAuthToken, getAuthToken, setAuthToken } from "../../api/request";
import {
  companyMembershipApi,
  type MembershipState,
} from "../../api/modules/companyMembership";
import CaptchaField, { type CaptchaFieldHandle } from "../Login/CaptchaField";
import type { PublicCaptchaConfig } from "../Login/captchaAdapters";
import { apiErrorMessage } from "../../utils/apiError";
import PhoneBinding from "./PhoneBinding";

export default function ExistingMember({ token }: { token: string }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [form] = Form.useForm<{ username: string; password: string }>();
  const [state, setState] = useState<MembershipState | null>(null);
  const [name, setName] = useState("");
  const [captcha, setCaptcha] = useState<PublicCaptchaConfig | null>(null);
  const captchaRef = useRef<CaptchaFieldHandle>(null);
  const [ready, setReady] = useState(false);
  const [reset, setReset] = useState(0);
  const [retry, setRetry] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [accepted, setAccepted] = useState(false);
  const [consent, setConsent] = useState(false);
  const [archive, setArchive] = useState(false);
  const [offline, setOffline] = useState(false);
  const [progress, setProgress] = useState<
    "waiting_for_tasks" | "offline_confirmation_required" | "completed" | null
  >(null);
  const pending = useRef(false);
  const loadIdentity = useCallback(async () => {
    const [identity, user] = await Promise.all([
      companyMembershipApi.state(),
      authApi.me(),
    ]);
    setState(identity);
    setName(user.username);
  }, []);
  useEffect(() => {
    let active = true;
    const init = async () => {
      setLoading(true);
      setError("");
      try {
        if (getAuthToken()) await loadIdentity();
        else {
          const config = await authApi.getCaptcha();
          if (active) setCaptcha(config);
        }
      } catch (err) {
        if (active)
          setError(apiErrorMessage(err, t("companyAccounts.loadFailed"), t));
      } finally {
        if (active) setLoading(false);
      }
    };
    void init();
    return () => {
      active = false;
    };
  }, [loadIdentity, t, retry]);
  const login = async (values: { username: string; password: string }) => {
    if (pending.current || !ready) return;
    pending.current = true;
    setBusy(true);
    setError("");
    try {
      const captchaToken = await captchaRef.current?.getToken();
      const result = await authApi.login(
        values.username,
        values.password,
        captchaToken,
      );
      setAuthToken(result.access_token, false);
      form.resetFields(["password"]);
      await loadIdentity();
    } catch (err) {
      setError(apiErrorMessage(err, t("companyAccounts.loadFailed"), t));
    } finally {
      pending.current = false;
      setBusy(false);
      setReady(false);
      setReset((n) => n + 1);
    }
  };
  const accept = async () => {
    if (pending.current || !consent) return;
    pending.current = true;
    setBusy(true);
    setError("");
    try {
      const result = await companyMembershipApi.accept(token);
      if (result.state === "completed") {
        clearAuthToken();
        setProgress("completed");
      } else setAccepted(true);
    } catch (err) {
      setError(apiErrorMessage(err, t("companyAccounts.saveFailed"), t));
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };
  const transfer = async () => {
    if (pending.current) return;
    pending.current = true;
    setBusy(true);
    setError("");
    try {
      const result = await companyMembershipApi.transfer(
        token,
        archive,
        offline,
      );
      setProgress(result.state);
      if (result.state === "completed") clearAuthToken();
      else if (result.state === "waiting_for_tasks") setOffline(false);
    } catch (err) {
      setError(apiErrorMessage(err, t("companyAccounts.saveFailed"), t));
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };
  if (progress === "completed")
    return (
      <Space direction="vertical">
        <Alert
          type="success"
          showIcon
          message={t("companyMembership.transferDone")}
        />
        <Button
          type="primary"
          onClick={() => navigate("/login", { replace: true })}
        >
          {t("companyMembership.backToLogin")}
        </Button>
      </Space>
    );
  return (
    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
      {error && <Alert type="error" showIcon message={error} />}
      {error && !busy && (
        <Button onClick={() => setRetry((value) => value + 1)}>
          {t("companyAccounts.refresh")}
        </Button>
      )}
      {!state ? (
        <Form
          form={form}
          layout="vertical"
          onFinish={login}
          disabled={busy || loading}
        >
          <Form.Item
            name="username"
            label={t("companyMembership.activationUsername")}
            rules={[{ required: true }]}
          >
            <Input autoComplete="username" />
          </Form.Item>
          <Form.Item
            name="password"
            label={t("companyMembership.currentPassword")}
            rules={[{ required: true }]}
          >
            <Input.Password autoComplete="current-password" />
          </Form.Item>
          {captcha && (
            <CaptchaField
              ref={captchaRef}
              config={captcha}
              resetKey={reset}
              slideHint={t("login.slideHint")}
              slideVerifiedLabel={t("login.slideVerified")}
              unsupportedLabel={t("login.unsupportedCaptcha")}
              onReadyChange={setReady}
            />
          )}
          <Button
            htmlType="submit"
            type="primary"
            loading={busy || loading}
            disabled={!ready}
          >
            {t("companyMembership.signInContinue")}
          </Button>
        </Form>
      ) : (
        <>
          <p>{t("companyMembership.acceptingAs", { username: name })}</p>
          {!state.phone_verified && (
            <>
              <Alert
                type="warning"
                showIcon
                message={t("companyMembership.phoneBindingRequired")}
              />
              <PhoneBinding onBound={loadIdentity} />
            </>
          )}
          {state.origin !== "personal" && (
            <Alert
              type="warning"
              showIcon
              message={t("companyMembership.personalOriginRequired")}
            />
          )}
          {!accepted ? (
            <>
              <Checkbox
                checked={consent}
                disabled={busy}
                onChange={(event) => setConsent(event.target.checked)}
              >
                {t("companyMembership.activationConsent")}
              </Checkbox>
              <Button
                type="primary"
                loading={busy}
                disabled={
                  !consent ||
                  !state.phone_verified ||
                  state.origin !== "personal"
                }
                onClick={() => void accept()}
              >
                {t("companyMembership.acceptInvitation")}
              </Button>
            </>
          ) : (
            <>
              <Alert
                type="info"
                showIcon
                message={t("companyMembership.transitionHint")}
              />
              {state.kind === "owner" && (
                <Checkbox
                  checked={archive}
                  disabled={busy}
                  onChange={(event) => setArchive(event.target.checked)}
                >
                  {t("companyMembership.archiveConsent")}
                </Checkbox>
              )}
              {progress && (
                <Alert
                  type="warning"
                  showIcon
                  message={t(`companyMembership.transfer_${progress}`)}
                />
              )}
              {progress === "offline_confirmation_required" && (
                <Checkbox
                  checked={offline}
                  disabled={busy}
                  onChange={(event) => setOffline(event.target.checked)}
                >
                  {t("companyMembership.offlineConsent")}
                </Checkbox>
              )}
              <Button
                type="primary"
                loading={busy}
                disabled={
                  (state.kind === "owner" && !archive) ||
                  (progress === "offline_confirmation_required" && !offline)
                }
                onClick={() => void transfer()}
              >
                {t("companyMembership.confirmTransfer")}
              </Button>
            </>
          )}
        </>
      )}
    </Space>
  );
}
