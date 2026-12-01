import { useEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input } from "antd";
import { useTranslation } from "react-i18next";
import { authApi } from "../../api/modules/auth";
import { companyMembershipApi } from "../../api/modules/companyMembership";
import CaptchaField, { type CaptchaFieldHandle } from "./CaptchaField";
import { clearAuthToken } from "../../api/request";
import type { PublicCaptchaConfig } from "./captchaAdapters";
import { apiErrorMessage } from "../../utils/apiError";

interface ResetValues {
  username: string;
  phone: string;
  sms_code: string;
  new_password: string;
  confirm_password: string;
}
export default function CompanyPasswordReset() {
  const { t } = useTranslation();
  const [form] = Form.useForm<ResetValues>();
  const [captcha, setCaptcha] = useState<PublicCaptchaConfig | null>(null);
  const [available, setAvailable] = useState(false);
  const [ready, setReady] = useState(false);
  const [reset, setReset] = useState(0);
  const [retry, setRetry] = useState(0);
  const captchaRef = useRef<CaptchaFieldHandle>(null);
  const pending = useRef(false);
  const [busy, setBusy] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [completed, setCompleted] = useState(false);
  const [proof, setProof] = useState<{
    phone: string;
    id: string;
    expires: number;
  } | null>(null);
  const [retryAt, setRetryAt] = useState(0);
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    let active = true;
    setError("");
    setAvailable(false);
    void authApi
      .getRegistration()
      .then((config) => {
        if (active) {
          setCaptcha(config.captcha);
          setAvailable(config.sms_available);
        }
      })
      .catch((err) => {
        if (active)
          setError(apiErrorMessage(err, t("companyAccounts.loadFailed"), t));
      });
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [t, retry]);
  const send = async () => {
    if (pending.current || !available || !ready || Date.now() < retryAt) return;
    try {
      await form.validateFields(["phone"]);
    } catch {
      return;
    }
    if (pending.current) return;
    pending.current = true;
    setSending(true);
    setError("");
    setProof(null);
    form.setFieldValue("sms_code", "");
    const phone = form.getFieldValue("phone");
    try {
      const result = await authApi.sendPhoneCode({
        phone,
        captcha_token: await captchaRef.current?.getToken(),
      });
      setProof({
        phone,
        id: result.challenge_id,
        expires: Date.now() + result.expires_in * 1000,
      });
      setRetryAt(Date.now() + result.retry_after * 1000);
    } catch (err) {
      setRetryAt(Date.now() + 60000);
      setError(apiErrorMessage(err, t("apiErrors.COMPANY_SMS_UNAVAILABLE"), t));
    } finally {
      pending.current = false;
      setSending(false);
      setReady(false);
      setReset((value) => value + 1);
    }
  };
  const resetPassword = async (values: ResetValues) => {
    if (pending.current) return;
    if (!proof || proof.phone !== values.phone || proof.expires <= Date.now()) {
      setError(t("companyMembership.smsProofRequired"));
      return;
    }
    pending.current = true;
    setBusy(true);
    setError("");
    try {
      await companyMembershipApi.resetOwnPassword({
        username: values.username.trim(),
        phone: values.phone,
        challenge_id: proof.id,
        sms_code: values.sms_code,
        new_password: values.new_password,
      });
      clearAuthToken();
      setCompleted(true);
      setProof(null);
      form.resetFields();
    } catch (err) {
      setError(apiErrorMessage(err, t("companyAccounts.saveFailed"), t));
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };
  if (completed)
    return (
      <>
        <Alert
          showIcon
          type="success"
          message={t("companyMembership.passwordResetDone")}
        />
        {error && <Alert type="error" showIcon message={error} />}
        <Button type="primary" href="/login">
          {t("companyMembership.returnToLogin")}
        </Button>
      </>
    );
  const seconds = Math.max(0, Math.ceil((retryAt - now) / 1000));
  return (
    <Form
      form={form}
      layout="vertical"
      disabled={busy || sending}
      onFinish={resetPassword}
      onValuesChange={(changed) => {
        if ("phone" in changed) {
          setProof(null);
          setReady(false);
          setRetryAt(0);
          setReset((value) => value + 1);
          setError("");
          form.setFieldValue("sms_code", "");
        }
      }}
    >
      {error && <Alert type="error" showIcon message={error} />}
      {!available && (
        <>
          {captcha && (
            <Alert
              type="warning"
              showIcon
              message={t("apiErrors.COMPANY_SMS_UNAVAILABLE")}
            />
          )}
          <Button onClick={() => setRetry((value) => value + 1)}>
            {t("companyMembership.retryVerification")}
          </Button>
        </>
      )}
      <p>{t("companyMembership.resetOwnPasswordHint")}</p>
      <Form.Item
        name="username"
        label={t("login.username")}
        rules={[{ required: true, whitespace: true }]}
      >
        <Input autoComplete="username" maxLength={64} />
      </Form.Item>
      <Form.Item
        name="phone"
        label={t("companyMembership.phone")}
        rules={[
          { required: true },
          {
            pattern: /^1[3-9]\d{9}$/,
            message: t("companyMembership.phoneInvalid"),
          },
        ]}
      >
        <Input autoComplete="tel" inputMode="tel" maxLength={11} />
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
      <Form.Item>
        <Button
          onClick={() => void send()}
          loading={sending}
          disabled={!available || !ready || busy || seconds > 0}
        >
          {seconds
            ? t("companyAccounts.smsRetry", { seconds })
            : t("companyAccounts.sendSms")}
        </Button>
        {available && !ready && !proof && seconds === 0 && (
          <div>{t("companyAccounts.verifyBeforeSms")}</div>
        )}
      </Form.Item>
      <Form.Item
        name="sms_code"
        label={t("companyMembership.smsCode")}
        rules={[
          { required: true },
          {
            pattern: /^\d{6}$/,
            message: t("companyMembership.smsCodeInvalid"),
          },
        ]}
      >
        <Input inputMode="numeric" autoComplete="one-time-code" maxLength={6} />
      </Form.Item>
      <Form.Item
        name="new_password"
        label={t("companyMembership.resetNewPassword")}
        rules={[
          { required: true },
          { min: 8 },
          {
            pattern: /^(?=.*[A-Za-z])(?=.*\d).+$/,
            message: t("companyAccounts.passwordHint"),
          },
        ]}
      >
        <Input.Password autoComplete="new-password" maxLength={200} />
      </Form.Item>
      <Form.Item
        name="confirm_password"
        label={t("companyMembership.resetConfirmPassword")}
        dependencies={["new_password"]}
        rules={[
          { required: true },
          {
            validator: async (_, value) => {
              if (value !== form.getFieldValue("new_password"))
                throw new Error(t("companyMembership.resetPasswordMismatch"));
            },
          },
        ]}
      >
        <Input.Password autoComplete="new-password" maxLength={200} />
      </Form.Item>
      <Button
        type="primary"
        htmlType="submit"
        loading={busy}
        disabled={sending || !proof || proof.expires <= now}
      >
        {t("companyMembership.resetOwnPassword")}
      </Button>
    </Form>
  );
}
