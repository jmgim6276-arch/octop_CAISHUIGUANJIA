import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import ContentUpdateDrawer from "./ContentUpdateDrawer";
import { contentUpdatesApi as api } from "../../api/modules/contentUpdates";

vi.mock("../../api/modules/contentUpdates", () => ({
  contentUpdatesApi: { check: vi.fn(), install: vi.fn() },
}));
vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t }) };
});
beforeEach(() => vi.clearAllMocks());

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
  await waitFor(() =>
    expect(
      screen.queryByText("contentUpdates.checkFailed"),
    ).not.toBeInTheDocument(),
  );
  expect(
    screen.getByRole("button", { name: "contentUpdates.update" }),
  ).toBeDisabled();
});
