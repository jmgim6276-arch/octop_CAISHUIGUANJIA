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
