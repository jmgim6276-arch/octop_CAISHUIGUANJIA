import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import CustomerGrant from "./CustomerGrant";

const state = vi.hoisted(() => ({
  list: vi.fn(),
  account: vi.fn(),
  updateGrant: vi.fn(),
  prepare: vi.fn(),
  t: (key: string) => key,
}));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: state.t }) }));
vi.mock("../../hooks/useServerTimezone", () => ({
  useServerTimezone: () => "Asia/Shanghai",
}));
vi.mock("../../api/modules/companyAccounts", () => ({
  companyAccountsApi: { list: state.list },
}));
vi.mock("../../api/modules/companyModels", () => ({ companyModelsApi: state }));

const status = (id: string) => ({
  account_id: id,
  key_id: "key-" + id,
  key_enabled: true,
  grant: {
    phase: "trial",
    token_allowance: 1000000,
    expires_at: 2000000000,
    enabled: 1,
  },
});
beforeEach(() => {
  vi.clearAllMocks();
  state.list.mockResolvedValue(
    ["a", "b"].map((id) => ({ account_id: id, name: id, members: [] })),
  );
});
async function select(id: string) {
  fireEvent.mouseDown(screen.getByRole("combobox"));
  fireEvent.click(await screen.findByText(`${id} · ${id} · ${id}`));
}

it("shows per-member reports and warns when under ten percent remains", async () => {
  state.account.mockResolvedValue({
    ...status("a"),
    reported_usage: {
      issued: 1,
      pending: 0,
      untracked: 0,
      tokens: 953000,
      synced_at: 1800000000,
      details: [
        {
          member_id: "m",
          username: "member-x",
          key_id: "key-a",
          model: "m1",
          expert: "alpha",
          calls: 3,
          input_tokens: 900000,
          output_tokens: 53000,
          last_call: 1800000000,
        },
      ],
    },
  });
  render(<CustomerGrant onDirty={vi.fn()} onOpenKey={vi.fn()} />);
  await select("a");
  expect(
    await screen.findByText("companyModels.lowAllowance"),
  ).toBeInTheDocument();
  expect(screen.getByText("member-x")).toBeInTheDocument();
  expect(screen.getByText((47000).toLocaleString())).toBeInTheDocument();
});

it("withholds a remaining estimate for missing offline reports", async () => {
  state.account.mockResolvedValue({
    ...status("a"),
    reported_usage: {
      issued: 1,
      pending: 1,
      overdue: 1,
      untracked: 0,
      tokens: 200000,
      synced_at: null,
      details: [],
    },
  });
  render(<CustomerGrant onDirty={vi.fn()} onOpenKey={vi.fn()} />);
  await select("a");
  expect(
    await screen.findByText("companyModels.usageOverdue"),
  ).toBeInTheDocument();
  expect(screen.queryByText((800000).toLocaleString())).not.toBeInTheDocument();
});

it("assigns a missing key without saving or replacing the existing allowance", async () => {
  const existing = { ...status("a"), key_id: null };
  existing.grant.token_allowance = 2345678;
  state.account.mockResolvedValue(existing);
  state.prepare.mockImplementation(async () => {
    state.account.mockResolvedValue({ ...existing, key_id: "assigned-a" });
  });
  render(<CustomerGrant onDirty={vi.fn()} onOpenKey={vi.fn()} />);
  await select("a");
  const allocate = await screen.findByRole("button", {
    name: "companyModels.allocateKey",
  });
  expect(screen.getByRole("spinbutton")).toHaveValue("2345678");
  fireEvent.change(screen.getByRole("spinbutton"), {
    target: { value: "3000000" },
  });
  expect(allocate).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "companyModels.cancel" }));
  fireEvent.click(allocate);
  await waitFor(() => expect(state.prepare).toHaveBeenCalledWith("a"));
  expect(await screen.findByText(/assigned-a/)).toBeInTheDocument();
  expect(screen.getByRole("spinbutton")).toHaveValue("2345678");
  expect(state.updateGrant).not.toHaveBeenCalled();
  expect(
    screen.queryByRole("button", { name: "companyModels.allocateKey" }),
  ).not.toBeInTheDocument();
});

it("does not show a previous customer's late response under the new selection", async () => {
  let complete;
  state.account.mockImplementation((id) =>
    id === "a"
      ? new Promise((resolve) => {
          complete = resolve;
        })
      : Promise.resolve(status("b")),
  );
  render(<CustomerGrant onDirty={vi.fn()} onOpenKey={vi.fn()} />);
  await select("a");
  await select("b");
  expect(await screen.findByText(/key-b/)).toBeInTheDocument();
  await act(async () => complete(status("a")));
  expect(screen.queryByText(/key-a/)).not.toBeInTheDocument();
  expect(screen.getByText(/key-b/)).toBeInTheDocument();
});

it("locks customer selection while an allowance edit is dirty and saves to the same customer", async () => {
  state.account.mockImplementation((id) => Promise.resolve(status(id)));
  state.updateGrant.mockResolvedValue(undefined);
  const onDirty = vi.fn();
  render(<CustomerGrant onDirty={onDirty} onOpenKey={vi.fn()} />);
  await select("a");
  fireEvent.change(await screen.findByRole("spinbutton"), {
    target: { value: "2000000" },
  });
  expect(screen.getByRole("combobox")).toBeDisabled();
  fireEvent.click(
    screen.getByRole("button", { name: "companyModels.saveGrant" }),
  );
  await waitFor(() =>
    expect(state.updateGrant).toHaveBeenCalledWith("a", {
      enabled: true,
      token_allowance: 2000000,
    }),
  );
  await waitFor(() => expect(screen.getByRole("combobox")).not.toBeDisabled());
  expect(onDirty).toHaveBeenCalledWith(true);
});

it("requires evidence before enabling a returned customer's remaining allowance", async () => {
  const current = status("a");
  state.account.mockResolvedValue({
    ...current,
    grant: {
      ...current.grant,
      enabled: 0,
      reconciliation_required: 1,
      reconciliation_ceiling: 1000000,
    },
  });
  state.updateGrant.mockResolvedValue(undefined);
  render(<CustomerGrant onDirty={vi.fn()} onOpenKey={vi.fn()} />);
  await select("a");
  expect(
    await screen.findByText("companyModels.remainingReviewHint"),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole("switch"));
  fireEvent.click(
    screen.getByRole("button", { name: "companyModels.saveGrant" }),
  );
  expect(
    await screen.findByText("companyModels.remainingReviewRequired"),
  ).toBeInTheDocument();
  expect(state.updateGrant).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("textbox"), {
    target: {
      value: "Final usage checked in cloud console; 42 tokens remain.",
    },
  });
  fireEvent.change(screen.getByRole("spinbutton"), { target: { value: "42" } });
  fireEvent.click(
    screen.getByRole("button", { name: "companyModels.saveGrant" }),
  );
  await waitFor(() =>
    expect(state.updateGrant).toHaveBeenCalledWith("a", {
      enabled: true,
      token_allowance: 42,
      reconciliation_note:
        "Final usage checked in cloud console; 42 tokens remain.",
    }),
  );
});
