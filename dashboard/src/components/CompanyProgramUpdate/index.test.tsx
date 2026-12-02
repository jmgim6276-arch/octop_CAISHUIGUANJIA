import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import type { OctopUser } from "../../api/modules/auth";
import {
  programUpdatesApi as api,
  type ProgramStatus,
} from "../../api/modules/programUpdates";
import { CurrentUserProvider } from "../../hooks/useCurrentUser";
import Panel, { CompanyProgramUpdatePrompt } from "./index";

const { t } = vi.hoisted(() => ({ t: (key: string) => key }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t }) }));
vi.mock("../../api/modules/programUpdates", () => ({
  programUpdatesApi: { status: vi.fn(), check: vi.fn(), apply: vi.fn() },
}));
const user: OctopUser = {
  id: 19,
  username: "fixture",
  display_name: "QA",
  role: "admin",
  company_auth_mode: "client",
};
const ready: ProgramStatus = {
  phase: "ready",
  current_version: "1.0.3",
  desktop: true,
  downloaded: 100,
  size: 100,
  release: {
    build: "a".repeat(64),
    version: "1.0.4",
    notes: "Synthetic update",
  },
};
function view(client = true) {
  return (
    <MemoryRouter>
      <CurrentUserProvider
        user={{ ...user, company_auth_mode: client ? "client" : "local" }}
        setUser={vi.fn()}
      >
        <CompanyProgramUpdatePrompt />
        <Panel />
      </CurrentUserProvider>
    </MemoryRouter>
  );
}
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.status).mockResolvedValue(ready);
  vi.mocked(api.check).mockResolvedValue(ready);
  vi.mocked(api.apply).mockResolvedValue();
});

it("keeps local installations out of company updates", async () => {
  render(view(false));
  await Promise.resolve();
  expect(api.status).not.toHaveBeenCalled();
  expect(api.check).not.toHaveBeenCalled();
  expect(api.apply).not.toHaveBeenCalled();
});
it("keeps an ordinary member out of the administrator-only update link", async () => {
  render(
    <MemoryRouter>
      <CurrentUserProvider
        user={{ ...user, role: "user", permissions: [] }}
        setUser={vi.fn()}
      >
        <CompanyProgramUpdatePrompt />
      </CurrentUserProvider>
    </MemoryRouter>,
  );
  await waitFor(() => expect(api.status).toHaveBeenCalledOnce());
  expect(
    screen.queryByRole("link", { name: "programUpdates.openSettings" }),
  ).not.toBeInTheDocument();
});
it("links to the existing update settings and waits for an explicit restart", async () => {
  render(view());
  expect(
    await screen.findByRole("link", { name: "programUpdates.openSettings" }),
  ).toHaveAttribute("href", "/admin/advanced?tab=updates");
  expect(api.apply).not.toHaveBeenCalled();
  fireEvent.click(
    await screen.findByRole("button", { name: "programUpdates.restart" }),
  );
  await waitFor(() => expect(api.apply).toHaveBeenCalledOnce());
});
it("prevents a web client from starting the native installer", async () => {
  vi.mocked(api.status).mockResolvedValue({ ...ready, desktop: false });
  render(view());
  expect(
    await screen.findByRole("button", { name: "programUpdates.restart" }),
  ).toBeDisabled();
  expect(screen.getByText("programUpdates.desktopRequired")).toBeVisible();
});
it("shows an idle or permission rejection without losing the downloaded release", async () => {
  vi.mocked(api.apply).mockRejectedValue(new Error("busy"));
  render(view());
  fireEvent.click(
    await screen.findByRole("button", { name: "programUpdates.restart" }),
  );
  expect(await screen.findByText("busy")).toBeVisible();
  expect(
    screen.getByRole("button", { name: "programUpdates.restart" }),
  ).toBeEnabled();
});
