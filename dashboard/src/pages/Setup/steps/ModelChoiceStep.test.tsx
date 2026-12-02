import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

const mocks = vi.hoisted(() => ({ companyModels: vi.fn() }));
vi.mock("../wizardClient", () => ({
  resolveSetupProbeToken: async () => "setup-test-token",
  wizardApi: { companyModels: mocks.companyModels },
}));
vi.mock("./ModelStep", () => ({ default: () => <div>自定义服务商配置</div> }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));
import ModelChoiceStep from "./ModelChoiceStep";

beforeEach(() => vi.clearAllMocks());

describe("company model choices", () => {
  it("continues with only a model reference, without asking for credentials", async () => {
    mocks.companyModels.mockResolvedValue({
      available: true,
      default_model: "model-a",
      models: [{ id: "model-a", name: "公司模型 A" }],
    });
    const onCompanyContinue = vi.fn();
    render(
      <ModelChoiceStep
        onBack={vi.fn()}
        onSkip={vi.fn()}
        onContinue={vi.fn()}
        onCompanyContinue={onCompanyContinue}
      />,
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "wizard.company.use" }),
    );
    expect(onCompanyContinue).toHaveBeenCalledWith("model-a");
    expect(screen.queryByText("API Key")).not.toBeInTheDocument();
    expect(screen.queryByText("自定义服务商配置")).not.toBeInTheDocument();
  });
  it("requires an explicit choice when the operator has not set a default", async () => {
    mocks.companyModels.mockResolvedValue({
      available: true,
      default_model: null,
      models: [{ id: "model-a", name: "公司模型 A" }],
    });
    render(
      <ModelChoiceStep
        onBack={vi.fn()}
        onSkip={vi.fn()}
        onContinue={vi.fn()}
        onCompanyContinue={vi.fn()}
      />,
    );
    expect(
      await screen.findByRole("button", { name: "wizard.company.use" }),
    ).toBeDisabled();
  });
  it("offers self configuration when company credentials have not been provisioned", async () => {
    mocks.companyModels.mockResolvedValue({
      available: false,
      default_model: null,
      models: [],
    });
    render(
      <ModelChoiceStep
        onBack={vi.fn()}
        onSkip={vi.fn()}
        onContinue={vi.fn()}
        onCompanyContinue={vi.fn()}
      />,
    );
    expect(await screen.findByText("自定义服务商配置")).toBeInTheDocument();
    expect(screen.getByText("wizard.company.unavailable")).toBeInTheDocument();
  });
});
