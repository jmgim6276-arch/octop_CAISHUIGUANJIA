import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { message } from "@/utils/antdMessage";
import { authApi } from "../../api/modules/auth";
import { setAuthToken } from "../../api";
import LoginPage from "./index";

vi.mock("../../context/ThemeContext", () => ({
  useTheme: () => ({ isDark: false }),
}));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));
vi.mock("../../api/modules/auth", () => ({
  authApi: {
    getAuthStatus: () =>
      Promise.resolve({ setup_required: false, company_auth_mode: "client" }),
    getOauthStatus: () => Promise.resolve({ providers: [] }),
    getLdapStatus: () => Promise.resolve({ enabled: false }),
    getCaptcha: () => Promise.resolve({ provider: "none" }),
    getRegistration: vi.fn(),
    register: vi.fn(),
    sendPhoneCode: vi.fn(),
    login: vi.fn(),
  },
}));
vi.mock("../../api", () => ({
  setAuthToken: vi.fn(),
  clearAuthToken: vi.fn(),
  setRememberLoginPreference: vi.fn(),
}));
vi.mock("../../utils/locale", () => ({
  applyGuestLocale: vi.fn(),
  applyUserLocale: vi.fn(),
}));
vi.mock("../../i18n", () => ({ refreshServerLabels: vi.fn() }));
vi.mock("@/utils/antdMessage", () => ({ message: { error: vi.fn() } }));
vi.mock("./CaptchaField", async () => {
  const { useEffect, forwardRef, useImperativeHandle } = await import("react");
  return {
    default: forwardRef(function ReadyCaptcha(
      {
        onReadyChange,
        resetKey,
      }: { onReadyChange: (ready: boolean) => void; resetKey: number },
      ref,
    ) {
      useEffect(() => onReadyChange(true), [onReadyChange, resetKey]);
      useImperativeHandle(ref, () => ({
        getToken: async () => "test-only-token",
      }));
      return <span data-testid="captcha" />;
    }),
  };
});

beforeEach(() => vi.clearAllMocks());

it("explains the first-use wait, prevents duplicate login and allows retry after failure", async () => {
  let fail!: (reason: Error) => void;
  vi.mocked(authApi.login).mockImplementationOnce(
    () =>
      new Promise((_, reject) => {
        fail = reject;
      }),
  );
  render(
    <MemoryRouter>
      <LoginPage />
    </MemoryRouter>,
  );
  await screen.findByText("companyAccounts.loginHint");
  const username = screen.getByPlaceholderText("login.username");
  const password = screen.getByPlaceholderText("login.password");
  fireEvent.change(username, { target: { value: "customer" } });
  fireEvent.change(password, { target: { value: "test-password" } });
  const submit = screen.getByRole("button", { name: "login.submit" });
  fireEvent.click(submit);
  fireEvent.keyDown(password, { key: "Enter", code: "Enter", keyCode: 13 });
  await waitFor(() => expect(authApi.login).toHaveBeenCalledOnce());
  expect(screen.getByRole("status")).toHaveTextContent(
    "companyAccounts.preparingWorkspace",
  );
  expect(username).toBeDisabled();
  expect(password).toBeDisabled();
  expect(setAuthToken).not.toHaveBeenCalled();
  await act(async () => fail(new Error("offline")));
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
  expect(username).toBeEnabled();
  expect(password).toHaveValue("test-password");
  vi.mocked(authApi.login).mockRejectedValueOnce(new Error("offline again"));
  fireEvent.click(submit);
  await waitFor(() => expect(authApi.login).toHaveBeenCalledTimes(2));
});

it.each([
  [401, "AUTH_FAILED", "认证失败。", "login.invalidCredentials"],
  [403, "AUTH_FAILED", "认证失败。", "认证失败。"],
  [401, "COMPANY_SESSION_REVOKED", "请重新登录。", "请重新登录。"],
  [429, "LOGIN_LOCKED", "请稍后重试。", "请稍后重试。"],
  [400, "CAPTCHA_FAILED", "请重新验证。", "请重新验证。"],
  [409, "COMPANY_CONTENT_ACCOUNT_MISMATCH", "请联系管理员。", "请联系管理员。"],
])(
  "reports the right sign-in error for %i %s",
  async (status, code, detail, expected) => {
    const body = JSON.stringify({ error: { code, message: detail } });
    vi.mocked(authApi.login).mockRejectedValueOnce(
      new Error(`Request failed: ${status} - ${body}`),
    );
    render(
      <MemoryRouter>
        <LoginPage />
      </MemoryRouter>,
    );
    await screen.findByText("companyAccounts.loginHint");
    fireEvent.change(screen.getByLabelText("login.username"), {
      target: { value: "customer" },
    });
    fireEvent.change(screen.getByLabelText("login.password"), {
      target: { value: "test-password" },
    });
    const submit = screen.getByRole("button", { name: "login.submit" });
    await waitFor(() => expect(submit).toBeEnabled());
    fireEvent.click(submit);
    await waitFor(() => expect(message.error).toHaveBeenCalledWith(expected));
    expect(setAuthToken).not.toHaveBeenCalled();
    expect(submit).toBeEnabled();
  },
);

async function registerTrialWithoutSession(loginError?: string) {
  vi.mocked(authApi.getRegistration).mockResolvedValue({
    trial_hours: 24,
    phone_required: true,
    sms_available: true,
    captcha: { provider: "slider" },
  });
  vi.mocked(authApi.sendPhoneCode).mockResolvedValue({
    challenge_id: "qa-challenge",
    expires_in: 300,
    retry_after: 60,
  });
  vi.mocked(authApi.register).mockResolvedValue({
    username: "trial",
    expires_at: 1794400000,
    login_error: loginError,
  });
  render(
    <MemoryRouter>
      <LoginPage />
    </MemoryRouter>,
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "companyAccounts.registerLink" }),
  );
  await screen.findByText("companyAccounts.trialHint");
  const username = screen.getByLabelText("login.username");
  const password = screen.getByLabelText("login.password");
  const confirm = screen.getByLabelText("companyAccounts.confirmPassword");
  const phoneField = screen.getByLabelText("companyAccounts.phone");
  const slider = screen.getByTestId("captcha");
  const smsButton = screen.getByRole("button", {
    name: "companyAccounts.sendSms",
  });
  expect(
    phoneField.compareDocumentPosition(slider) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(
    slider.compareDocumentPosition(smsButton) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  fireEvent.change(username, { target: { value: "trial" } });
  fireEvent.change(password, { target: { value: "FictionalSecure617!" } });
  fireEvent.change(confirm, { target: { value: "different" } });
  expect(
    screen.getByText("companyAccounts.passwordMismatch"),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "companyAccounts.registerSubmit" }),
  ).toBeDisabled();
  fireEvent.change(confirm, { target: { value: "FictionalSecure617!" } });
  fireEvent.change(screen.getByLabelText("companyAccounts.phone"), {
    target: { value: "13800138000" },
  });
  const send = screen.getByRole("button", { name: "companyAccounts.sendSms" });
  await waitFor(() => expect(send).toBeEnabled());
  fireEvent.click(send);
  await screen.findByText("companyAccounts.smsSent");
  fireEvent.change(screen.getByLabelText("companyAccounts.smsCode"), {
    target: { value: "123456" },
  });
  const submit = screen.getByRole("button", {
    name: "companyAccounts.registerSubmit",
  });
  await waitFor(() => expect(submit).toBeEnabled());
  fireEvent.click(submit);
  fireEvent.keyDown(confirm, { key: "Enter", keyCode: 13 });
  await screen.findByText("companyAccounts.registered");
  expect(authApi.register).toHaveBeenCalledOnce();
  expect(authApi.register).toHaveBeenCalledWith({
    username: "trial",
    password: "FictionalSecure617!",
    contact: "",
    phone: "13800138000",
    challenge_id: "qa-challenge",
    sms_code: "123456",
  });
  expect(authApi.login).not.toHaveBeenCalled();
  expect(setAuthToken).not.toHaveBeenCalled();
  expect(screen.getByLabelText("login.password")).toHaveValue("");
  expect(screen.getByLabelText("login.username")).toHaveValue("trial");
}

it("registers a trial with confirmed password, then returns to sign-in without auto-login", async () => {
  await registerTrialWithoutSession();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

it("explains missing expert access after registration without prompting another signup", async () => {
  await registerTrialWithoutSession("COMPANY_CONTENT_ACCOUNT_MISMATCH");
  expect(screen.getByRole("alert")).toHaveTextContent(
    "login.contentAccountMismatch",
  );
});

it("keeps the usual login retry hint for other preparation failures", async () => {
  await registerTrialWithoutSession("COMPANY_CONTENT_STORAGE");
  expect(screen.getByRole("alert")).toHaveTextContent(
    "companyAccounts.registeredLoginRetry",
  );
});

it("keeps registration closed if its remote configuration cannot load and lets the user retry", async () => {
  vi.mocked(authApi.getRegistration).mockRejectedValueOnce(
    new Error("offline"),
  );
  render(
    <MemoryRouter>
      <LoginPage />
    </MemoryRouter>,
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "companyAccounts.registerLink" }),
  );
  await screen.findByRole("alert");
  expect(
    screen.getByRole("button", { name: "companyAccounts.registerSubmit" }),
  ).toBeDisabled();
  fireEvent.click(
    screen.getByRole("button", { name: "companyAccounts.backToLogin" }),
  );
  await screen.findByRole("button", { name: "companyAccounts.registerLink" });
  vi.mocked(authApi.getRegistration).mockResolvedValue({
    trial_hours: 24,
    phone_required: true,
    sms_available: true,
    captcha: { provider: "slider" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "companyAccounts.registerLink" }),
  );
  await screen.findByLabelText("companyAccounts.confirmPassword");
  expect(authApi.getRegistration).toHaveBeenCalledTimes(2);
});

it("automatically enters the workspace after verified registration returns a session", async () => {
  vi.mocked(authApi.getRegistration).mockResolvedValue({
    trial_hours: 24,
    captcha: { provider: "none" },
    phone_required: true,
    sms_available: true,
  });
  vi.mocked(authApi.sendPhoneCode).mockResolvedValue({
    challenge_id: "auto-proof",
    expires_in: 300,
    retry_after: 60,
  });
  vi.mocked(authApi.register).mockResolvedValue({
    username: "trial",
    expires_at: 1794400000,
    login: {
      access_token: "fiction-session",
      token_type: "Bearer",
      expires_in: 3600,
      user: {
        id: 1,
        username: "trial",
        role: "user",
        display_name: "trial",
        locale: "zh",
        permissions: [],
      },
    },
  });
  render(
    <MemoryRouter>
      <LoginPage />
    </MemoryRouter>,
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "companyAccounts.registerLink" }),
  );
  await screen.findByText("companyAccounts.trialHint");
  fireEvent.change(screen.getByLabelText("login.username"), {
    target: { value: "trial" },
  });
  fireEvent.change(screen.getByLabelText("login.password"), {
    target: { value: "FictionalSecure617!" },
  });
  fireEvent.change(screen.getByLabelText("companyAccounts.confirmPassword"), {
    target: { value: "FictionalSecure617!" },
  });
  fireEvent.change(screen.getByLabelText("companyAccounts.phone"), {
    target: { value: "13800138000" },
  });
  const send = screen.getByRole("button", { name: "companyAccounts.sendSms" });
  await waitFor(() => expect(send).toBeEnabled());
  fireEvent.click(send);
  fireEvent.click(send);
  await screen.findByText("companyAccounts.smsSent");
  expect(authApi.sendPhoneCode).toHaveBeenCalledOnce();
  fireEvent.change(screen.getByLabelText("companyAccounts.smsCode"), {
    target: { value: "123456" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "companyAccounts.registerSubmit" }),
  );
  await waitFor(() =>
    expect(setAuthToken).toHaveBeenCalledWith("fiction-session", true),
  );
  expect(authApi.login).not.toHaveBeenCalled();
});

it("closes registration when SMS is unavailable", async () => {
  vi.mocked(authApi.getRegistration).mockResolvedValue({
    trial_hours: 24,
    captcha: { provider: "none" },
    phone_required: true,
    sms_available: false,
  });
  render(
    <MemoryRouter>
      <LoginPage />
    </MemoryRouter>,
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "companyAccounts.registerLink" }),
  );
  await screen.findByText("apiErrors.COMPANY_SMS_UNAVAILABLE");
  fireEvent.change(screen.getByLabelText("companyAccounts.phone"), {
    target: { value: "13800138000" },
  });
  expect(
    screen.getByRole("button", { name: "companyAccounts.sendSms" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "companyAccounts.registerSubmit" }),
  ).toBeDisabled();
});
