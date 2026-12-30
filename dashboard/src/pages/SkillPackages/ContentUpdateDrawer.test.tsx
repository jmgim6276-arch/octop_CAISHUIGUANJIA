import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import ContentUpdateDrawer from "./ContentUpdateDrawer";
import { WorkspaceUpdateBadge } from "./ContentUpdateBadge";
import {
  contentUpdatesApi as api,
  type ContentChanges,
} from "../../api/modules/contentUpdates";
import { CurrentUserProvider } from "../../hooks/useCurrentUser";

vi.mock("../../api/modules/contentUpdates", () => ({
  contentUpdatesApi: { check: vi.fn(), changes: vi.fn(), install: vi.fn() },
}));
vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t }) };
});
const changes: ContentChanges = {
  from_version: "1.0.3",
  to_version: "1.0.5",
  items: [
    {
      kind: "skill",
      id: "tax",
      ui_id: "tax-skill",
      name: "Tax skill",
      change: "updated",
      reasons: ["files"],
      package_ids: ["tax"],
    },
    {
      kind: "package",
      id: "tax",
      ui_id: "kxcz_abc",
      name: "Tax package",
      change: "updated",
      reasons: ["dependencies"],
      package_ids: [],
    },
    {
      kind: "expert",
      id: "tax",
      ui_id: "tax",
      name: "Tax advisor",
      change: "removed",
      reasons: [],
      package_ids: [],
    },
  ],
};

it("labels only the bound workspace skill at the installed baseline", () => {
  const skill = {
    kind: "workspace" as const,
    slug: "tax-skill",
    companySource: { id: "tax", version: "1.0.3" },
  };
  const { rerender } = render(
    <WorkspaceUpdateBadge skill={skill} changes={changes} />,
  );
  expect(screen.getByText("contentUpdates.sourceUpdated")).toBeInTheDocument();
  for (const source of [
    undefined,
    { id: "other", version: "1.0.3" },
    { id: "tax", version: "1.0.2" },
  ]) {
    rerender(
      <WorkspaceUpdateBadge
        skill={{ ...skill, companySource: source }}
        changes={changes}
      />,
    );
    expect(screen.queryByText("contentUpdates.sourceUpdated")).toBeNull();
  }
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.check).mockResolvedValue({
    installed_version: "1.0.3",
    receipt_pending: false,
    latest: { version: "1.0.5", size: 100, notes: "New release" },
  });
  vi.mocked(api.changes).mockResolvedValue(changes);
});

it("shares the preview with badges, groups by kind, and clears changes after installation", async () => {
  const badges = vi.fn();
  const refresh = vi.fn();
  vi.mocked(api.install).mockResolvedValue({
    version: "1.0.5",
    experts: 1,
    personal_copies: 0,
    receipt_pending: false,
  });
  render(
    <CurrentUserProvider
      user={{
        id: 13,
        username: "client",
        display_name: "Client",
        role: "user",
        locale: "en",
        company_auth_mode: "client",
      }}
      setUser={vi.fn()}
    >
      <ContentUpdateDrawer onChanges={badges} onInstalled={refresh} />
    </CurrentUserProvider>,
  );
  await waitFor(() => expect(badges).toHaveBeenCalledWith(changes));
  fireEvent.click(screen.getByRole("button", { name: "contentUpdates.title" }));
  await screen.findByText("Tax skill");
  expect(api.check).toHaveBeenCalledOnce();
  expect(api.changes).toHaveBeenCalledOnce();
  expect(api.changes).toHaveBeenCalledWith("1.0.5");
  expect(screen.getByText("contentUpdates.reasons.files")).toBeInTheDocument();
  expect(screen.getByText("contentUpdates.belongsTo")).toBeInTheDocument();
  fireEvent.click(screen.getByText("contentUpdates.groups.package"));
  await screen.findByText("Tax package");
  expect(
    screen.getByText("contentUpdates.reasons.dependencies"),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByText("contentUpdates.groups.expert"));
  await screen.findByText("Tax advisor");
  expect(
    screen.getByText("contentUpdates.actions.removed"),
  ).toBeInTheDocument();
  fireEvent.click(
    screen.getByRole("button", { name: "contentUpdates.update" }),
  );
  await screen.findByText("contentUpdates.installed");
  expect(badges).toHaveBeenLastCalledWith(null);
  expect(screen.queryByText("Tax skill")).not.toBeInTheDocument();
  expect(refresh).toHaveBeenCalledOnce();
});

it.each(["old authority", "different baseline", "stale release"])(
  "keeps whole-release installation available without guessing changes for %s",
  async (scenario) => {
    if (scenario === "old authority") {
      vi.mocked(api.changes).mockRejectedValueOnce(new Error("404"));
    } else {
      vi.mocked(api.changes).mockResolvedValueOnce({
        ...changes,
        ...(scenario === "different baseline"
          ? { from_version: "1.0.4" }
          : { to_version: "1.0.6" }),
      });
    }
    render(<ContentUpdateDrawer />);
    fireEvent.click(
      screen.getByRole("button", { name: "contentUpdates.title" }),
    );
    await screen.findByText("contentUpdates.detailsUnavailable");
    expect(screen.queryByText("Tax skill")).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "contentUpdates.update" }),
    ).toBeEnabled();
  },
);

it("requires an install action and keeps the installed state when a receipt is pending", async () => {
  vi.mocked(api.check).mockResolvedValue({
    installed_version: null,
    receipt_pending: false,
    latest: { version: "1.0.2", size: 5000, notes: "Verified release notes" },
  });
  vi.mocked(api.install).mockResolvedValue({
    version: "1.0.2",
    experts: 17,
    personal_copies: 1,
    receipt_pending: true,
  });
  const refresh = vi.fn();
  render(<ContentUpdateDrawer onInstalled={refresh} />);
  fireEvent.click(screen.getByRole("button", { name: "contentUpdates.title" }));
  await screen.findByText("Verified release notes");
  expect(api.install).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("button", { name: "contentUpdates.install" }),
  );
  await screen.findByText("contentUpdates.installed");
  expect(api.install).toHaveBeenCalledWith("1.0.2");
  expect(refresh).toHaveBeenCalledOnce();
  expect(screen.getByText("contentUpdates.receiptPending")).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "contentUpdates.update" }),
  ).toBeDisabled();
});

it("shows a localized retryable check failure and does not offer a downgrade", async () => {
  vi.mocked(api.check).mockRejectedValueOnce(
    new Error("Request failed: 500 Internal Server Error"),
  );
  render(<ContentUpdateDrawer onInstalled={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "contentUpdates.title" }));
  await screen.findByText("contentUpdates.checkFailed");
  vi.mocked(api.check).mockResolvedValue({
    installed_version: "1.0.10",
    receipt_pending: false,
    latest: { version: "1.0.9", size: 5000, notes: "Older published release" },
  });
  fireEvent.click(screen.getByRole("button", { name: "contentUpdates.check" }));
  await screen.findByText("Older published release");
  expect(api.changes).not.toHaveBeenCalled();
  await waitFor(() =>
    expect(
      screen.queryByText("contentUpdates.checkFailed"),
    ).not.toBeInTheDocument(),
  );
  expect(
    screen.getByRole("button", { name: "contentUpdates.update" }),
  ).toBeDisabled();
});
