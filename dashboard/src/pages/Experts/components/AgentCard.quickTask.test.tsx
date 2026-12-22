import { fireEvent, render, screen, cleanup } from "@testing-library/react";
import { afterEach, beforeEach, describe, it, expect, vi } from "vitest";
import type { OctopAgent } from "../../../context/AgentContext";
import { AgentCard } from "./AgentCard";

const mocks = vi.hoisted(() => ({
  user: { id: 7, role: "user", permissions: ["experts"] },
  select: vi.fn(),
  navigate: vi.fn(),
  read: vi.fn(),
  customer: vi.fn(),
}));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (k: string) => k, i18n: { language: "zh" } }),
}));
vi.mock("react-router-dom", () => ({ useNavigate: () => mocks.navigate }));
vi.mock("../../../context/AgentContext", () => ({
  useAgent: () => ({ setActiveAgent: mocks.select }),
}));
vi.mock("../../../hooks/useCurrentUser", () => ({
  useCurrentUser: () => mocks.user,
}));
vi.mock("../../../api/request", () => ({ request: async () => ({}) }));
vi.mock("../../Customers/selection", () => ({
  selectedCustomer: mocks.customer,
}));
vi.mock("../../Chat/hooks/chatStore", () => ({ readInputDraft: mocks.read }));
vi.mock("../../Chat/hooks/useExpertQuickCards", () => ({
  useExpertChatWelcome: (a: OctopAgent | null) => ({
    quickCards: a
      ? [{ title: "Check", prompt: "Verify the ledger", description: "Review" }]
      : [],
  }),
}));
vi.mock("./iconForName", () => ({ ExpertIcon: () => null }));
vi.mock("../../Agent/Workspace/components/WorkspaceDrawer", () => ({
  default: ({ agentId, open }: { agentId: string; open: boolean }) =>
    open ? "workspace-" + agentId : null,
}));
vi.mock("../../../components/MbtiPersonaTag", () => ({ default: () => null }));
vi.mock("../../Chat/components/RemoteExpertHint", () => ({
  default: () => null,
}));
vi.mock("./AgentMoreActions", () => ({ default: () => null }));
vi.mock("./PublishTemplateButton", () => ({ default: () => null }));
vi.mock("./SubagentCatalogDrawer", () => ({ default: () => null }));
vi.mock("./SkillCatalogDrawer", () => ({ default: () => null }));
vi.mock("./ChannelCatalogDrawer", () => ({ default: () => null }));
vi.mock("./MemoryCatalogDrawer", () => ({ default: () => null }));
vi.mock("./MbtiCatalogDrawer", () => ({ default: () => null }));
vi.mock("./ToolCatalogDrawer", () => ({ default: () => null }));
vi.mock("./PluginCatalogDrawer", () => ({ default: () => null }));

function show(extra: Partial<OctopAgent> = {}) {
  const agent = {
    agent_id: "target",
    name: "Ledger expert",
    state: "running",
    is_owner: true,
    config: {},
    ...extra,
  } as OctopAgent;
  render(
    <AgentCard
      agent={agent}
      onEdit={vi.fn()}
      onDeleted={vi.fn()}
      onStateChange={vi.fn()}
    />,
  );
}
beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal("IntersectionObserver", undefined);
  mocks.user.permissions = ["experts"];
  mocks.customer.mockReturnValue("customer-A");
  mocks.read.mockReturnValue("Original draft");
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("opens original conversations and workspace without offering new task shortcuts in history", () => {
  show({ company_archived: true });
  expect(screen.queryByText("Check")).toBeNull();
  fireEvent.click(screen.getByText("experts.historyFiles"));
  expect(screen.getByText("workspace-target")).toBeInTheDocument();
  fireEvent.click(screen.getByText("experts.historyThreads"));
  expect(mocks.navigate).toHaveBeenCalledWith("/conversations?agent=target");
  expect(mocks.select).not.toHaveBeenCalled();
});
describe("expert shortcut draft protection", () => {
  it("cancels without selecting a new agent or overwriting a customer's existing draft", () => {
    show();
    fireEvent.click(screen.getByText("Check"));
    expect(mocks.read).toHaveBeenCalledWith(
      JSON.stringify([7, "target", "customer-A"]),
      null,
    );
    fireEvent.click(screen.getByText("common.cancel"));
    expect(mocks.select).not.toHaveBeenCalled();
    expect(mocks.navigate).not.toHaveBeenCalled();
  });
  it("only appends the task after explicit confirmation", () => {
    show();
    fireEvent.click(screen.getByText("Check"));
    expect(mocks.select).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("toolSettings.tasks.append"));
    expect(mocks.navigate).toHaveBeenCalledWith("/chat/target", {
      state: {
        newChat: true,
        prefillInput: "Original draft\n\nVerify the ledger",
      },
    });
  });
  it("rejects confirmation after the customer changes", () => {
    show();
    fireEvent.click(screen.getByText("Check"));
    mocks.customer.mockReturnValue("customer-B");
    fireEvent.click(screen.getByText("toolSettings.tasks.append"));
    expect(mocks.navigate).not.toHaveBeenCalled();
  });
  it("uses the shared viewer scope without looking up a local customer and avoids duplicate text", () => {
    mocks.read.mockReturnValue("Verify the ledger");
    show({ is_shared: true, is_owner: false });
    fireEvent.click(screen.getByText("Check"));
    expect(mocks.read).toHaveBeenCalledWith(
      JSON.stringify([7, "target"]),
      null,
    );
    expect(mocks.customer).not.toHaveBeenCalled();
    expect(mocks.navigate).toHaveBeenCalledWith("/chat/target", {
      state: { newChat: true, prefillInput: "Verify the ledger" },
    });
  });
  it("hides shortcuts for an unauthorized user", () => {
    mocks.user.permissions = [];
    show();
    expect(screen.queryByText("Check")).toBeNull();
    expect(mocks.read).not.toHaveBeenCalled();
  });
});
