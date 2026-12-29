import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import KeyPool from "./KeyPool";

const state = vi.hoisted(() => ({
  keys: vi.fn(),
  history: vi.fn(),
  keyRemark: vi.fn().mockRejectedValue(new Error("unverified")),
  t: (key: string, options?: { ready: number; shown: number }) =>
    key === "companyModels.registrationPage"
      ? `${key} ${options?.ready}/${options?.shown}`
      : key,
}));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: state.t }) }));
vi.mock("../../hooks/useServerTimezone", () => ({
  useServerTimezone: () => "Asia/Shanghai",
}));
vi.mock("../../api/modules/companyModels", () => ({ companyModelsApi: state }));
const key = (id: string) => ({
  key_id: id,
  workspace: "ws-example",
  region: "cn-beijing",
  description: "",
  enabled: 1,
  account_id: `account-${id}`,
  customer_name: "Same company name",
  owner_username: `owner-${id}`,
  ownership_status: "bound",
  lifecycle: "bound",
});
const page = (ids: string[]) => ({
  keys: ids.map(key),
  total: ids.length,
  offset: 0,
  limit: 25,
});
const props = () => ({
  refreshKey: 1,
  catalogPublished: true,
  onDirty: vi.fn(),
  onChanged: vi.fn(),
  disabled: false,
  mutate: vi.fn(),
  onOpenCustomer: vi.fn(),
});
beforeEach(() => {
  vi.clearAllMocks();
  state.keys.mockResolvedValue(page(["one", "two"]));
  state.history.mockResolvedValue([]);
});

const free = (id: string) => ({
  ...key(id),
  account_id: null,
  customer_name: null,
  owner_username: null,
  ownership_status: "unassigned",
  lifecycle: "available",
});

it("does not offer an unbound quarantined key for registration or retirement", async () => {
  state.keys.mockResolvedValue({
    ...page(["old"]),
    keys: [{ ...free("old"), enabled: 0, lifecycle: "quarantined" }],
  });
  render(<KeyPool {...props()} />);
  expect(await screen.findByText("companyModels.unbound")).toBeVisible();
  expect(screen.getByText("companyModels.lifecycle.quarantined")).toBeVisible();
  expect(screen.getByText("companyModels.disabled")).toBeVisible();
  expect(screen.getByText("companyModels.registrationPage 0/1")).toBeVisible();
  expect(screen.queryByText("companyModels.assignable")).toBeNull();
  expect(screen.queryByText("companyModels.retireKey")).toBeNull();
  expect(screen.queryByText("companyModels.reuseKey")).toBeNull();
});

it("counts only enabled, available, unbound keys on this page", async () => {
  state.keys.mockResolvedValue({
    ...page([]),
    total: 51,
    keys: [
      free("ready"),
      { ...free("disabled"), enabled: 0 },
      { ...free("retired"), lifecycle: "retired" },
      { ...key("assigned"), lifecycle: "available" },
      { ...key("pending"), lifecycle: "pending_retirement" },
    ],
  });
  render(<KeyPool {...props()} />);
  expect(
    await screen.findByText("companyModels.registrationPage 1/5"),
  ).toBeVisible();
  expect(screen.getAllByText("companyModels.assignable")).toHaveLength(1);
  expect(screen.getByText("companyModels.retireKey")).toBeVisible();
  expect(screen.getByText("companyModels.reuseKey")).toBeVisible();
});

it("requires a published catalog even when a free key is enabled", async () => {
  state.keys.mockResolvedValue({ ...page(["one"]), keys: [free("one")] });
  const p = props();
  const { rerender } = render(<KeyPool {...p} catalogPublished={false} />);
  expect(
    await screen.findByText("companyModels.registrationNoCatalog"),
  ).toBeVisible();
  await screen.findByText("companyModels.lifecycle.available");
  expect(screen.queryByText("companyModels.assignable")).toBeNull();
  rerender(<KeyPool {...p} />);
  expect(await screen.findByText("companyModels.assignable")).toBeVisible();
});

it("opens the stable customer ID despite duplicate customer names", async () => {
  const p = props();
  render(<KeyPool {...p} />);
  const buttons = await screen.findAllByRole("button", {
    name: "companyModels.openCustomer",
  });
  expect(screen.getByText(/owner-one/)).toBeInTheDocument();
  fireEvent.click(buttons[1]);
  expect(p.onOpenCustomer).toHaveBeenCalledWith("account-two");
});

it("ignores late history responses after selecting a different key", async () => {
  let finish: (value: unknown[]) => void = () => {};
  state.history.mockImplementation((id: string) =>
    id === "one"
      ? new Promise((resolve) => {
          finish = resolve;
        })
      : Promise.resolve([]),
  );
  render(<KeyPool {...props()} />);
  const buttons = await screen.findAllByRole("button", {
    name: "companyModels.bindingHistory",
  });
  fireEvent.click(buttons[0]);
  fireEvent.click(buttons[1]);
  await screen.findByText("companyModels.noBindingHistory");
  await act(async () =>
    finish([
      {
        binding_id: "old",
        customer_name: "Stale customer",
        account_id: "old",
        bound_at: null,
        closed_at: null,
        usage_baseline: null,
        final_usage: null,
      },
    ]),
  );
  expect(screen.queryByText(/Stale customer/)).not.toBeInTheDocument();
});

it("applies a fresh reverse lookup after the operator has searched elsewhere", async () => {
  const p = props();
  const { rerender } = render(<KeyPool {...p} lookup={{ keyId: "one" }} />);
  await waitFor(() =>
    expect(state.keys).toHaveBeenLastCalledWith("one", "", 0),
  );
  const input = screen.getByRole("searchbox", {
    name: "companyModels.searchKeys",
  });
  fireEvent.change(input, { target: { value: "elsewhere" } });
  fireEvent.keyDown(input, { key: "Enter", code: "Enter", charCode: 13 });
  await waitFor(() =>
    expect(state.keys).toHaveBeenLastCalledWith("elsewhere", "", 0),
  );
  rerender(<KeyPool {...p} lookup={{ keyId: "one" }} />);
  await waitFor(() =>
    expect(state.keys).toHaveBeenLastCalledWith("one", "", 0),
  );
  expect(input).toHaveValue("one");
});

it("shows the matched member, shared company key and confirmed cloud remark together", async () => {
  state.keys.mockResolvedValue({
    ...page(["one"]),
    keys: [
      {
        ...key("one"),
        matched_members: [{ username: "staff", masked_phone: "139****5678" }],
      },
    ],
  });
  state.keyRemark.mockResolvedValueOnce({
    suggested_remark: "QA / owner-one / account-one",
    confirmed: true,
  });
  render(<KeyPool {...props()} />);
  expect(
    await screen.findByText(/staff.*139\*\*\*\*5678.*Same company name.*one/),
  ).toBeInTheDocument();
  expect(
    await screen.findByText("QA / owner-one / account-one"),
  ).toBeInTheDocument();
  expect(screen.queryByText("13912345678")).not.toBeInTheDocument();
});
