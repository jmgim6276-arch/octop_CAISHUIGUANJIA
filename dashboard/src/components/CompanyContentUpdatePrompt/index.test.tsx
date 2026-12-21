import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import type { OctopUser } from "../../api/modules/auth";
import { contentUpdatesApi as api } from "../../api/modules/contentUpdates";
import { CurrentUserProvider } from "../../hooks/useCurrentUser";
import CompanyContentUpdatePrompt from "./index";

vi.mock("../../api/modules/contentUpdates", () => ({
  contentUpdatesApi: { check: vi.fn(), install: vi.fn() },
}));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

const customer: OctopUser = {
  id: 17,
  username: "customer",
  display_name: "Customer",
  role: "user",
  locale: "zh",
  company_auth_mode: "client",
};
const newer = {
  installed_version: "2026.11.9",
  receipt_pending: false,
  latest: { version: "2026.11.10", size: 5000, notes: "Company release" },
};
function prompt(user: OctopUser | null = customer, path = "/") {
  return (
    <MemoryRouter initialEntries={[path]}>
      <CurrentUserProvider user={user} setUser={vi.fn()}>
        <CompanyContentUpdatePrompt />
      </CurrentUserProvider>
    </MemoryRouter>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
  vi.mocked(api.check).mockResolvedValue(newer);
});

it.each(["/skill-packages", "/personalization/skills"])(
  "keeps the release notice without a duplicate link on %s",
  async (path) => {
    render(prompt(customer, path));
    expect(await screen.findByRole("status")).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  },
);

it("checks only for customer clients and never installs from the reminder", async () => {
  const view = render(prompt({ ...customer, company_auth_mode: "local" }));
  expect(api.check).not.toHaveBeenCalled();
  view.rerender(prompt());
  const link = await screen.findByRole("link", {
    name: "contentUpdates.goToPackages",
  });
  expect(link).toHaveAttribute("href", "/skill-packages");
  view.rerender(prompt());
  expect(api.check).toHaveBeenCalledOnce();
  expect(api.install).not.toHaveBeenCalled();
  fireEvent.click(link);
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
});

it("scopes dismissal to the user, session and release", async () => {
  const view = render(prompt());
  fireEvent.click(
    await screen.findByRole("button", {
      name: "contentUpdates.dismissReminder",
    }),
  );
  view.unmount();
  const again = render(prompt());
  await waitFor(() => expect(api.check).toHaveBeenCalledTimes(2));
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
  again.unmount();
  vi.mocked(api.check).mockResolvedValue({
    ...newer,
    latest: { ...newer.latest, version: "2026.11.11" },
  });
  render(prompt());
  expect(await screen.findByRole("status")).toBeInTheDocument();
});

it.each(["2026.11.10", "2026.11.11"])(
  "does not offer a stale version over %s",
  async (installed) => {
    vi.mocked(api.check).mockResolvedValue({
      ...newer,
      installed_version: installed,
    });
    render(prompt());
    await act(async () => {});
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  },
);

it("keeps a failed background check quiet", async () => {
  vi.mocked(api.check).mockRejectedValue(new Error("offline"));
  render(prompt());
  await act(async () => {});
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

it("ignores a late check if an installation finishes first", async () => {
  let finish!: (value: typeof newer) => void;
  vi.mocked(api.check).mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  render(prompt());
  act(() => window.dispatchEvent(new Event("company-content:installed")));
  await act(async () => finish(newer));
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
});

it("clears the reminder after a successful manual installation", async () => {
  render(prompt());
  await screen.findByRole("status");
  act(() => window.dispatchEvent(new Event("company-content:installed")));
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
});
