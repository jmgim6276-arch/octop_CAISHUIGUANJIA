import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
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
      return null;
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

it("registers a trial with confirmed password, then returns to sign-in without auto-login", async () => {
  vi.mocked(authApi.getRegistration).mockResolvedValue({
    trial_hours: 24,
    captcha: { provider: "slider" },
  });
  vi.mocked(authApi.register).mockResolvedValue({
    username: "trial",
    expires_at: 1794400000,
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
    captcha_token: "test-only-token",
  });
  expect(authApi.login).not.toHaveBeenCalled();
  expect(setAuthToken).not.toHaveBeenCalled();
  expect(screen.getByLabelText("login.password")).toHaveValue("");
  expect(screen.getByLabelText("login.username")).toHaveValue("trial");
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
    captcha: { provider: "slider" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "companyAccounts.registerLink" }),
  );
  await screen.findByLabelText("companyAccounts.confirmPassword");
  expect(authApi.getRegistration).toHaveBeenCalledTimes(2);
});
