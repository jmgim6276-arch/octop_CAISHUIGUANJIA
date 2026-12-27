import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import ContentUpdateDrawer from "./ContentUpdateDrawer";
import {
  contentUpdatesApi as api,
  type RestoreResult,
} from "../../api/modules/contentUpdates";

vi.mock("../../api/modules/contentUpdates", () => ({
  contentUpdatesApi: {
    check: vi.fn(),
    changes: vi.fn(),
    install: vi.fn(),
    history: vi.fn(),
    restore: vi.fn(),
  },
}));
vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t }) };
});
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.check).mockResolvedValue({
    installed_version: "1.0.2",
    receipt_pending: false,
    latest: { version: "1.0.3", size: 5000, notes: "Current release" },
  });
  vi.mocked(api.history).mockResolvedValue({
    installed_version: "1.0.2",
    next_before: null,
    releases: [{ version: "1.0.0", size: 5000, notes: "Older release" }],
  });
  vi.mocked(api.changes).mockResolvedValue({
    from_version: "1.0.2",
    to_version: "1.0.3",
    items: [],
  });
});

async function chooseOldVersion() {
  fireEvent.click(screen.getByRole("button", { name: "contentUpdates.title" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "contentUpdates.openHistory" }),
  );
  const select = await screen.findByRole("combobox");
  fireEvent.mouseDown(select);
  fireEvent.click(await screen.findByTitle("1.0.0"));
  await screen.findByText("Older release");
}

it("requires a selected version and explicit confirmation and blocks concurrent updates", async () => {
  let finish!: (result: RestoreResult) => void;
  vi.mocked(api.restore).mockReturnValue(
    new Promise((resolve) => {
      finish = resolve;
    }),
  );
  const refresh = vi.fn();
  render(<ContentUpdateDrawer onInstalled={refresh} />);
  await chooseOldVersion();
  const restore = screen.getByRole("button", {
    name: "contentUpdates.restoreAction",
  });
  expect(restore).toBeDisabled();
  expect(api.restore).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(restore);
  await screen.findByText("contentUpdates.restoring");
  expect(api.restore).toHaveBeenCalledWith("1.0.0", "1.0.2");
  expect(
    screen.getByRole("button", { name: "contentUpdates.update" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "contentUpdates.check" }),
  ).toBeDisabled();
  vi.mocked(api.changes).mockResolvedValue({
    from_version: "1.0.0",
    to_version: "1.0.3",
    items: [
      {
        kind: "skill",
        id: "reintroduced",
        name: "Reintroduced skill",
        ui_id: "reintroduced",
        change: "added",
        package_ids: [],
        reasons: [],
      },
    ],
  });
  finish({
    version: "1.0.0",
    experts: 1,
    personal_copies: 2,
    retained_experts: 1,
    receipt_pending: true,
  });
  await screen.findByText("contentUpdates.restored");
  await screen.findByText("Reintroduced skill");
  expect(api.changes).toHaveBeenCalledTimes(2);
  expect(refresh).toHaveBeenCalledOnce();
  expect(
    screen.queryByText("contentUpdates.noItemChanges"),
  ).not.toBeInTheDocument();
  expect(screen.getByText("contentUpdates.receiptPending")).toBeInTheDocument();
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
});

it("rejects stale history and allows checking the current version again", async () => {
  vi.mocked(api.history).mockResolvedValue({
    installed_version: "1.0.3",
    releases: [],
    next_before: null,
  });
  render(<ContentUpdateDrawer onInstalled={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "contentUpdates.title" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "contentUpdates.openHistory" }),
  );
  await screen.findByText("contentUpdates.versionChanged");
  expect(api.restore).not.toHaveBeenCalled();
  expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "contentUpdates.check" }),
    ).toBeEnabled(),
  );
});

it("clears confirmation after a restore failure and requires reloading before retry", async () => {
  vi.mocked(api.restore).mockRejectedValue(new Error("HTTP 500"));
  render(<ContentUpdateDrawer onInstalled={vi.fn()} />);
  await chooseOldVersion();
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(
    screen.getByRole("button", { name: "contentUpdates.restoreAction" }),
  );
  await screen.findByText("contentUpdates.restoreFailed");
  expect(screen.getByRole("checkbox")).not.toBeChecked();
  expect(
    screen.getByRole("button", { name: "contentUpdates.restoreAction" }),
  ).toBeDisabled();
  fireEvent.click(
    screen.getByRole("button", { name: "contentUpdates.refreshHistory" }),
  );
  await waitFor(() =>
    expect(
      screen.queryByText("contentUpdates.restoreFailed"),
    ).not.toBeInTheDocument(),
  );
  expect(screen.getByRole("checkbox")).not.toBeChecked();
  expect(api.restore).toHaveBeenCalledOnce();
});

it("shows an empty history without a restoration action", async () => {
  vi.mocked(api.history).mockResolvedValue({
    installed_version: "1.0.2",
    releases: [],
    next_before: null,
  });
  render(<ContentUpdateDrawer onInstalled={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "contentUpdates.title" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "contentUpdates.openHistory" }),
  );
  await screen.findByText("contentUpdates.noHistory");
  expect(
    screen.queryByRole("button", { name: "contentUpdates.restoreAction" }),
  ).not.toBeInTheDocument();
});
