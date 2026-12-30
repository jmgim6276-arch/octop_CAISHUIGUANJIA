import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { Link, MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";
import { request } from "../../api/request";
import { AgentProvider, useAgent } from "../../context/AgentContext";
import { CurrentUserProvider } from "../../hooks/useCurrentUser";
import ExpertsPage from "./index";

vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t, i18n: { language: "zh" } }) };
});
vi.mock("../../api/request", () => ({
  request: vi.fn(),
  setActiveAgentId: vi.fn(),
}));
vi.mock("../../api/modules/bridge", () => ({
  bridgeApi: { list: async () => [] },
}));
vi.mock("../../components/PdfDocumentPreview", () => ({ default: () => null }));
vi.mock("./components/EditAgentDrawer", () => ({ default: () => null }));
vi.mock("./components/TeamDrawer", () => ({ default: () => null }));
vi.mock("./components/CreateFromExpertDrawer", () => ({
  default: ({ source }: { source: { kind: string } | null }) =>
    source?.kind ?? null,
}));
vi.mock("./components/AgentCard", () => ({
  AgentCard: ({ agent }: { agent: { name: string } }) => agent.name,
}));

function catalog(mode: "client" | "local", permissions: string[]) {
  return (
    <MemoryRouter initialEntries={["/experts?tab=library"]}>
      <CurrentUserProvider
        setUser={vi.fn()}
        user={{
          username: "demo",
          display_name: null,
          locale: "zh",
          id: 1,
          role: "user",
          company_auth_mode: mode,
          permissions,
        }}
      >
        <AgentProvider>
          <ExpertsPage />
        </AgentProvider>
      </CurrentUserProvider>
    </MemoryRouter>
  );
}

it("keeps built-in and community templates separate and refreshes installed experts after updates", async () => {
  let name = "Original";
  vi.mocked(request).mockImplementation(async (path) => {
    if (path === "/agents?include_archived=true")
      return [{ agent_id: "a1", name }];
    if (path === "/experts") return [{ id: "one", label: { zh: "Built-in" } }];
    if (path.startsWith("/experts/hub"))
      return {
        items: [{ id: "two", slug: "two", label: { zh: "Community" } }],
      };
    return [];
  });
  const view = render(catalog("client", ["experts", "skill_packages"]));
  fireEvent.click(await screen.findByText("Built-in"));
  expect(screen.queryByText("experts.published.emptyHint")).toBeNull();
  expect(screen.getByText("builtin")).toBeInTheDocument();
  expect(screen.getByText("contentUpdates.title")).toBeInTheDocument();

  fireEvent.click(screen.getByText("experts.expertMarket"));
  expect(screen.queryByText("contentUpdates.title")).not.toBeInTheDocument();
  fireEvent.click(
    await screen.findByText("experts.createFromMarket", {}, { timeout: 3000 }),
  );
  expect(screen.getByText("market")).toBeInTheDocument();

  fireEvent.click(screen.getByText("experts.myExperts"));
  expect(await screen.findByText("Original")).toBeInTheDocument();
  name = "Updated";
  act(() => {
    window.dispatchEvent(new Event("company-content:installed"));
  });
  expect(await screen.findByText("Updated")).toBeInTheDocument();
  expect(screen.getByText("contentUpdates.title")).toBeInTheDocument();
  view.rerender(catalog("client", ["experts"]));
  expect(screen.queryByText("contentUpdates.title")).not.toBeInTheDocument();
  view.rerender(catalog("local", ["experts", "skill_packages"]));
  expect(screen.queryByText("contentUpdates.title")).not.toBeInTheDocument();
});

it("keeps retired experts out of the default grid, exposes history and returns them on restore", async () => {
  let retired = true;
  vi.mocked(request).mockImplementation(async (path) =>
    path === "/agents?include_archived=true"
      ? [
          {
            agent_id: "first",
            name: "保留的旧专家",
            company_archived: retired,
          },
          { agent_id: "second", name: "继续提供的专家" },
          { agent_id: "third", name: "个人副本" },
        ]
      : [],
  );
  const view = render(catalog("client", ["experts"]));
  fireEvent.click(await screen.findByText("experts.myExperts"));
  expect(await screen.findByText("继续提供的专家")).toBeVisible();
  expect(screen.getByText("个人副本")).toBeVisible();
  expect(screen.queryByText("保留的旧专家")).toBeNull();
  fireEvent.click(screen.getByText("experts.history"));
  expect(await screen.findByText("保留的旧专家")).toBeVisible();
  retired = false;
  act(() => window.dispatchEvent(new Event("company-content:installed")));
  await waitFor(() => expect(screen.queryByText("experts.history")).toBeNull());
  expect(await screen.findByText("保留的旧专家")).toBeVisible();
  view.unmount();
});

it("opens a historical thread on its own agent without changing the workbench default", async () => {
  function Active() {
    const { agents, activeAgent } = useAgent();
    return (
      <>
        <span>
          {agents.map((a) => a.name).join(",")} / {activeAgent?.name}
        </span>
        <Link to="/chat">Home</Link>
      </>
    );
  }
  localStorage.setItem("octop:active-agent", "old");
  vi.mocked(request).mockImplementation(async (path) =>
    path === "/agents?include_archived=true"
      ? [
          {
            agent_id: "old",
            name: "历史",
            company_archived: true,
            state: "running",
          },
          { agent_id: "today", name: "在用", state: "running" },
        ]
      : [],
  );
  render(
    <MemoryRouter initialEntries={["/chat/old/thread"]}>
      <AgentProvider>
        <Active />
      </AgentProvider>
    </MemoryRouter>,
  );
  expect(await screen.findByText("在用 / 历史")).toBeVisible();
  expect(localStorage.getItem("octop:active-agent")).toBe("today");
  fireEvent.click(screen.getByText("Home"));
  expect(await screen.findByText("在用 / 在用")).toBeVisible();
});
