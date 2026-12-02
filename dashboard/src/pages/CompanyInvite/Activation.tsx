import { useEffect, useRef, useState } from "react";
import { Alert, Button, Checkbox, Form, Input, Space } from "antd";
import { useTranslation } from "react-i18next";
import { authApi } from "../../api/modules/auth";
import { companyMembershipApi } from "../../api/modules/companyMembership";
import CaptchaField, { type CaptchaFieldHandle } from "../Login/CaptchaField";
import type { PublicCaptchaConfig } from "../Login/captchaAdapters";
import { passwordPolicyIssue } from "../../utils/passwordPolicy";
import { apiErrorMessage } from "../../utils/apiError";

type Fields = {
  username: string;
  phone: string;
  password: string;
  confirm: string;
  sms_code: string;
  consent: boolean;
};
export default function InvitationActivation({
  token,
  client,
  username,
}: {
  token: string;
  client: boolean;
  username: string | null;
}) {
  const { t } = useTranslation();
  const [form] = Form.useForm<Fields>();
  const [captcha, setCaptcha] = useState<PublicCaptchaConfig | null>(null);
  const [ready, setReady] = useState(false);
  const [smsAvailable, setSmsAvailable] = useState(false);
  const [reset, setReset] = useState(0);
  const [retry, setRetry] = useState(0);
  const captchaRef = useRef<CaptchaFieldHandle>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [sending, setSending] = useState(false);
  const [done, setDone] = useState(false);
  const pending = useRef(false);
  const [proof, setProof] = useState<{
    id: string;
    phone: string;
    expires: number;
  } | null>(null);
  const [retryAt, setRetryAt] = useState(0);
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    let active = true;
    void authApi
      .getRegistration()
      .then((config) => {
        if (active) {
          setCaptcha(config.captcha);
          setSmsAvailable(config.sms_available);
        }
      })
      .catch((err) => {
        if (active)
          setError(apiErrorMessage(err, t("companyAccounts.loadFailed"), t));
      });
    const interval = window.setInterval(() => setNow(Date.now()), 1000);
    return () => {
      active = false;
      window.clearInterval(interval);
    };
  }, [t, retry]);
  const send = async () => {
    if (pending.current || !ready || !smsAvailable || Date.now() < retryAt)
      return;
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
      const captcha_token = await captchaRef.current?.getToken();
      const result = await authApi.sendPhoneCode({ phone, captcha_token });
      setProof({
        id: result.challenge_id,
        phone,
        expires: Date.now() + result.expires_in * 1000,
      });
      setRetryAt(Date.now() + result.retry_after * 1000);
    } catch (err) {
      setRetryAt(Date.now() + 60000);
      setError(apiErrorMessage(err, t("apiErrors.COMPANY_SMS_UNAVAILABLE"), t));
    } finally {
      setSending(false);
      pending.current = false;
      setReady(false);
      setReset((value) => value + 1);
    }
  };
  const activate = async (values: Fields) => {
    if (pending.current) return;
    if (!proof || proof.phone !== values.phone || proof.expires <= Date.now()) {
      setError(t("companyMembership.smsProofRequired"));
      return;
    }
    pending.current = true;
    setBusy(true);
    setError("");
    try {
      await companyMembershipApi.registerInvitation(
        {
          token,
          username: username || values.username,
          password: values.password,
          phone: values.phone,
          challenge_id: proof.id,
          sms_code: values.sms_code,
        },
        client,
      );
      form.resetFields();
      setProof(null);
      setDone(true);
    } catch (err) {
      setError(apiErrorMessage(err, t("companyAccounts.saveFailed"), t));
    } finally {
      setBusy(false);
      pending.current = false;
    }
  };
  if (done)
    return (
      <Alert
        type="success"
        showIcon
        message={t("companyMembership.activationDone")}
      />
    );
  const seconds = Math.max(0, Math.ceil((retryAt - now) / 1000));
  return (
    <Form
      form={form}
      layout="vertical"
      initialValues={{ username: username || "" }}
      onFinish={activate}
      disabled={busy || sending}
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
      {!smsAvailable && (
        <Button onClick={() => setRetry((value) => value + 1)}>
          {t("companyMembership.retryVerification")}
        </Button>
      )}
      {captcha && !smsAvailable && (
        <Alert
          type="warning"
          showIcon
          message={t("apiErrors.COMPANY_SMS_UNAVAILABLE")}
        />
      )}
      <Form.Item
        name="username"
        label={t("companyMembership.activationUsername")}
        rules={[{ required: true, whitespace: true }]}
      >
        <Input readOnly={!!username} autoComplete="username" maxLength={64} />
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
        <Input inputMode="tel" autoComplete="tel" maxLength={11} />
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
          loading={sending}
          disabled={busy || !ready || !smsAvailable || seconds > 0}
          onClick={() => void send()}
        >
          {seconds
            ? t("companyAccounts.smsRetry", { seconds })
            : t("companyAccounts.sendSms")}
        </Button>
        {smsAvailable && !ready && !proof && seconds === 0 && (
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
        name="password"
        label={t("companyMembership.choosePassword")}
        rules={[
          { required: true },
          {
            validator: (_, value) => {
              const issue = value ? passwordPolicyIssue(value) : null;
              if (!issue) return Promise.resolve();
              const key =
                issue === "too_short"
                  ? "account.passwordTooShort"
                  : issue === "too_common"
                  ? "account.passwordTooCommon"
                  : "account.passwordNeedLetterAndDigit";
              return Promise.reject(new Error(t(key, { min: 8 })));
            },
          },
        ]}
      >
        <Input.Password autoComplete="new-password" maxLength={200} />
      </Form.Item>
      <Form.Item
        name="confirm"
        label={t("companyMembership.confirmPassword")}
        dependencies={["password"]}
        rules={[
          { required: true },
          {
            validator: (_, value) =>
              value === form.getFieldValue("password")
                ? Promise.resolve()
                : Promise.reject(
                    new Error(t("companyMembership.passwordMismatch")),
                  ),
          },
        ]}
      >
        <Input.Password autoComplete="new-password" maxLength={200} />
      </Form.Item>
      <Form.Item
        name="consent"
        valuePropName="checked"
        rules={[
          {
            validator: (_, value) =>
              value === true
                ? Promise.resolve()
                : Promise.reject(
                    new Error(t("companyMembership.acceptRequired")),
                  ),
          },
        ]}
      >
        <Checkbox>{t("companyMembership.activationConsent")}</Checkbox>
      </Form.Item>
      <Space wrap>
        <Button
          type="primary"
          htmlType="submit"
          loading={busy}
          disabled={sending || !proof || proof.expires <= now}
        >
          {t("companyMembership.activateJoin")}
        </Button>
      </Space>
    </Form>
  );
}
