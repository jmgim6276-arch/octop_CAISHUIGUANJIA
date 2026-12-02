import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const mocks = vi.hoisted(() => ({
  status: vi.fn(),
  begin: vi.fn(),
  database: vi.fn(),
  navigate: vi.fn(),
}));
vi.mock("react-router-dom", () => ({ useNavigate: () => mocks.navigate }));
vi.mock("../../api/modules/auth", () => ({
  authApi: { getAuthStatus: mocks.status },
}));
vi.mock("../../i18n", () => ({ ensureLocaleBundle: vi.fn() }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key, i18n: { language: "zh" } }),
}));
vi.mock("./wizardClient", () => ({
  STEP_PASSWORD: 0,
  STEP_ADMIN: 2,
  STEP_MODEL: 3,
  STEP_FINISH: 4,
  wizardApi: { begin: mocks.begin, applyDatabase: mocks.database },
  wizardSession: {
    loadToken: () => null,
    saveToken: vi.fn(),
    loadStep: () => null,
    loadDraft: () => ({}),
    saveStep: vi.fn(),
    clearAll: vi.fn(),
  },
}));
vi.mock("./steps/AdminStep", () => ({ default: () => <div>管理员表单</div> }));
vi.mock("./steps/PasswordStep", () => ({
  default: ({ onVerified }: { onVerified: () => void }) => (
    <button onClick={onVerified}>初始化口令表单</button>
  ),
}));
vi.mock("./steps/ModelChoiceStep", () => ({ default: () => null }));
vi.mock("./steps/FinishStep", () => ({ default: () => null }));
vi.mock("../../components/BootOfflinePanel", () => ({
  default: ({ onRetry }: { onRetry: () => void }) => (
    <button onClick={onRetry}>重新连接</button>
  ),
}));

import SetupPage from "./index";

beforeEach(() => {
  vi.clearAllMocks();
  mocks.status.mockResolvedValue({
    setup_required: true,
    wizard_password_required: false,
    database_bound: false,
  });
  mocks.begin.mockResolvedValue({ wizard_token: "test-session" });
  mocks.database.mockResolvedValue({ ok: true });
});

describe("simplified setup", () => {
  it("opens the admin form after preparing local storage automatically", async () => {
    render(<SetupPage />);
    expect(await screen.findByText("管理员表单")).toBeInTheDocument();
    expect(mocks.database).toHaveBeenCalledWith({ driver: "sqlite" });
    expect(screen.queryByText("初始化口令表单")).not.toBeInTheDocument();
    expect(screen.queryByText("wizard.steps.database")).not.toBeInTheDocument();
  });
  it.each([false, true])(
    "keeps an existing database with password policy %s",
    async (passwordRequired) => {
      mocks.status.mockResolvedValue({
        setup_required: true,
        wizard_password_required: passwordRequired,
        database_bound: true,
      });
      render(<SetupPage />);
      if (passwordRequired) {
        fireEvent.click(await screen.findByText("初始化口令表单"));
      }
      await screen.findByText("管理员表单");
      expect(mocks.database).not.toHaveBeenCalled();
    },
  );
  it("blocks admin creation when storage initialization fails and allows retry", async () => {
    mocks.database.mockRejectedValueOnce(new Error("unavailable"));
    render(<SetupPage />);
    fireEvent.click(await screen.findByText("重新连接"));
    await screen.findByText("管理员表单");
    expect(mocks.database).toHaveBeenCalledTimes(2);
  });
  it("still supports an explicitly enabled setup-password policy", async () => {
    mocks.status.mockResolvedValue({
      setup_required: true,
      wizard_password_required: true,
      database_bound: false,
    });
    render(<SetupPage />);
    await waitFor(() =>
      expect(screen.getByText("初始化口令表单")).toBeInTheDocument(),
    );
    expect(mocks.begin).not.toHaveBeenCalled();
    expect(mocks.database).not.toHaveBeenCalled();
  });
});
