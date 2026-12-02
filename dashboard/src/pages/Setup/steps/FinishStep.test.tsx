import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const mocks = vi.hoisted(() => ({
  finish: vi.fn(),
  login: vi.fn(),
  navigate: vi.fn(),
  clear: vi.fn(),
}));
vi.mock("../wizardClient", () => ({
  resolveSetupProbeToken: async () => "setup-test-token",
  wizardApi: { finish: mocks.finish },
  wizardSession: { clearAll: mocks.clear },
}));
vi.mock("../../../api/modules/auth", () => ({
  authApi: { login: mocks.login },
}));
vi.mock("../../../api/request", () => ({ setAuthToken: vi.fn() }));
vi.mock("../../../i18n", () => ({ refreshServerLabels: vi.fn() }));
vi.mock("../../../utils/locale", () => ({ applyUserLocale: vi.fn() }));
vi.mock("react-router-dom", () => ({ useNavigate: () => mocks.navigate }));
vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t }) };
});
import FinishStep from "./FinishStep";

describe("setup completion", () => {
  it("stays on a retryable error instead of entering chat after a model save failure", async () => {
    mocks.finish
      .mockRejectedValueOnce(new Error("company model unavailable"))
      .mockResolvedValue({ ok: true });
    mocks.login.mockResolvedValue({
      access_token: "test-jwt",
      user: { locale: "zh" },
    });
    render(
      <FinishStep
        adminCreds={{ username: "test-admin", password: "TestPass12" }}
        providerDraft={null}
        companyModelId="model-a"
      />,
    );
    await screen.findByText("company model unavailable");
    expect(mocks.login).not.toHaveBeenCalled();
    expect(mocks.clear).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "common.retry" }));
    await waitFor(() => expect(mocks.login).toHaveBeenCalledOnce());
    expect(mocks.finish).toHaveBeenLastCalledWith(
      { provider_draft: null, company_model_id: "model-a" },
      "setup-test-token",
    );
  });
});
