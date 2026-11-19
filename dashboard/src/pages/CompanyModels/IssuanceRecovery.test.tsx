import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import IssuanceRecovery from "./IssuanceRecovery";
const api = vi.hoisted(() => ({
  pendingIssuance: vi.fn(),
  reconcileIssuance: vi.fn(),
  t: (key: string) => key,
}));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: api.t }) }));
vi.mock("../../api/modules/companyModels", () => ({ companyModelsApi: api }));
it("submits exact pending IDs with explicit evidence and keeps a failed draft", async () => {
  api.pendingIssuance.mockResolvedValue([
    { request_id: "pending-1", started_at: 100 },
  ]);
  api.reconcileIssuance.mockRejectedValue(
    new Error("pending requests changed"),
  );
  const onBusy = vi.fn();
  render(<IssuanceRecovery keyId="key" disabled={false} onBusy={onBusy} />);
  await screen.findByText("companyModels.interruptedHint");
  fireEvent.click(
    screen.getByRole("button", { name: "companyModels.reconcileInterrupted" }),
  );
  await screen.findAllByText("companyModels.confirmEvidence");
  expect(api.reconcileIssuance).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("companyModels.interruptedExpiry"), {
    target: { value: "2026-11-18T10:00:00" },
  });
  fireEvent.change(screen.getByRole("textbox"), {
    target: { value: "Verified upstream expiry after stopping the worker." },
  });
  fireEvent.click(
    screen.getByRole("checkbox", {
      name: "companyModels.issuingWorkersStopped",
    }),
  );
  fireEvent.click(
    screen.getByRole("checkbox", { name: "companyModels.upstreamStopped" }),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "companyModels.reconcileInterrupted" }),
  );
  await waitFor(() =>
    expect(api.reconcileIssuance).toHaveBeenCalledWith("key", {
      request_ids: ["pending-1"],
      latest_possible_expiry: Date.parse("2026-11-18T10:00:00") / 1000,
      workers_stopped: true,
      upstream_stopped: true,
      note: "Verified upstream expiry after stopping the worker.",
    }),
  );
  expect(
    await screen.findByText("pending requests changed"),
  ).toBeInTheDocument();
  expect(screen.getByRole("textbox")).toHaveValue(
    "Verified upstream expiry after stopping the worker.",
  );
  expect(onBusy).toHaveBeenLastCalledWith(false);
});
