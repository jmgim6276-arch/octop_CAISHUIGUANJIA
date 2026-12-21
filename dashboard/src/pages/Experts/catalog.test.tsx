import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";
import { request } from "../../api/request";
import { AgentProvider } from "../../context/AgentContext";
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
    if (path === "/agents") return [{ agent_id: "a1", name }];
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
