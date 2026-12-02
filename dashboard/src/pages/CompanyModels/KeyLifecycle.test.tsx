import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import KeyLifecycle from "./KeyLifecycle";
import type { CompanyModelKey } from "../../api/modules/companyModels";

const api = vi.hoisted(() => ({
  retireKey: vi.fn(),
  pendingIssuance: vi.fn().mockResolvedValue([]),
  validateReuse: vi.fn(),
  reuseKey: vi.fn(),
  t: (key: string) => key,
}));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: api.t }) }));
vi.mock("../../hooks/useServerTimezone", () => ({
  useServerTimezone: () => "Asia/Shanghai",
}));
vi.mock("../../api/modules/companyModels", () => ({ companyModelsApi: api }));
const modelKey: CompanyModelKey = {
  key_id: "qa-key",
  workspace: "ws-qa",
  region: "cn-beijing",
  description: "",
  enabled: 0,
  account_id: "old-account",
  customer_name: "QA",
  owner_username: "qa-owner",
  ownership_status: "bound",
  lifecycle: "pending_retirement",
};
const props = () => ({
  modelKey,
  onSaved: vi.fn(),
  onClose: vi.fn(),
  onDirty: vi.fn(),
});
beforeEach(() => vi.clearAllMocks());

it("requires retirement evidence and preserves the draft after a rejected retirement", async () => {
  api.retireKey.mockRejectedValue(new Error("safety window is still open"));
  const p = props();
  render(<KeyLifecycle {...p} />);
  fireEvent.click(
    screen.getByRole("button", { name: "companyModels.confirmRetirement" }),
  );
  await screen.findAllByText("companyModels.confirmEvidence");
  expect(api.retireKey).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("spinbutton"), {
    target: { value: "12345" },
  });
  fireEvent.change(screen.getByLabelText("companyModels.reconciledAt"), {
    target: { value: "2026-11-18T10:20:30" },
  });
  fireEvent.change(screen.getByLabelText("companyModels.evidenceNote"), {
    target: { value: "Checked in Aliyun" },
  });
  fireEvent.click(
    screen.getByRole("checkbox", { name: "companyModels.upstreamStopped" }),
  );
  fireEvent.click(
    screen.getByRole("checkbox", { name: "companyModels.requestsReconciled" }),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "companyModels.confirmRetirement" }),
  );
  await waitFor(() =>
    expect(api.retireKey).toHaveBeenCalledWith("qa-key", {
      final_usage: 12345,
      cutoff_at: Date.parse("2026-11-18T02:20:30Z") / 1000,
      upstream_stopped: true,
      requests_reconciled: true,
      note: "Checked in Aliyun",
    }),
  );
  await screen.findByText("safety window is still open");
  expect(screen.getByRole("spinbutton")).toHaveValue("12345");
  expect(p.onSaved).not.toHaveBeenCalled();
  expect(p.onClose).not.toHaveBeenCalled();
});

it("requires fresh model validation before enabling reuse and clears old usage evidence on revalidation", async () => {
  api.validateReuse.mockResolvedValue({
    check_id: "check-1",
    validated_at: Date.now() / 1000,
    expires_at: Date.now() / 1000 + 900,
  });
  const p = props();
  render(
    <KeyLifecycle
      {...p}
      modelKey={{ ...modelKey, lifecycle: "retired", account_id: null }}
    />,
  );
  expect(
    screen.getByRole("button", { name: "companyModels.returnToPool" }),
  ).toBeDisabled();
  fireEvent.click(
    screen.getByRole("button", { name: "companyModels.validateReuse" }),
  );
  await waitFor(() =>
    expect(screen.getByRole("spinbutton")).not.toBeDisabled(),
  );
  fireEvent.change(screen.getByRole("spinbutton"), {
    target: { value: "999" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "companyModels.validateReuse" }),
  );
  await waitFor(() => expect(api.validateReuse).toHaveBeenCalledTimes(2));
  expect(screen.getByRole("spinbutton")).toHaveValue("");
  expect(api.reuseKey).not.toHaveBeenCalled();
});
