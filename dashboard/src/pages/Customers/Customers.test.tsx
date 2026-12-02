import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import CustomersPage from "./index";
import CustomerSelector from "./CustomerSelector";
import { clearCustomerSelections, selectedCustomer } from "./selection";
import { customersApi } from "../../api/modules/customers";

vi.mock("../../hooks/useServerTimezone", () => ({
  useServerTimezone: () => "Asia/Shanghai",
}));
vi.mock("../../api/modules/customers", () => ({
  customersApi: {
    list: vi.fn(),
    inbox: vi.fn(),
    followups: vi.fn(),
    jobs: vi.fn(),
    trash: vi.fn(),
    settings: vi.fn(),
    save: vi.fn(),
    editFollowup: vi.fn(),
  },
}));
vi.mock("../../api/modules/provider", () => ({
  providerApi: { listResolvedModels: vi.fn().mockResolvedValue([]) },
}));

const customer = {
  id: "c1",
  name: "虚构甲公司",
  kind: "enterprise",
  aliases: [],
  tax_id: "",
  industry: "",
  contact: "",
  tags: [],
  notes: "",
  summary: "",
  summary_sources: [],
  material_count: 1,
  pending_count: 0,
  last_contact: 1793923200,
};

describe("customer management", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    clearCustomerSelections();
    vi.mocked(customersApi.list).mockResolvedValue([]);
    vi.mocked(customersApi.inbox).mockResolvedValue([]);
    vi.mocked(customersApi.followups).mockResolvedValue([]);
    vi.mocked(customersApi.jobs).mockResolvedValue([]);
    vi.mocked(customersApi.trash).mockResolvedValue([]);
    vi.mocked(customersApi.settings).mockResolvedValue({
      model_ref: "",
      paused: false,
    });
  });

  it("creates a customer from the empty state with only a name", async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <CustomersPage />
      </MemoryRouter>,
    );
    await screen.findByText("customers.empty");
    await user.click(
      screen.getAllByRole("button", { name: "customers.create" })[0],
    );
    await user.type(screen.getByLabelText("customers.name"), "虚构甲公司");
    await user.click(screen.getByRole("button", { name: "customers.save" }));
    await waitFor(() =>
      expect(customersApi.save).toHaveBeenCalledWith(
        expect.objectContaining({ name: "虚构甲公司" }),
        undefined,
      ),
    );
  });

  it("keeps suggestions unconfirmed until the user saves the confirmation", async () => {
    const user = userEvent.setup();
    vi.mocked(customersApi.list).mockResolvedValue([customer]);
    vi.mocked(customersApi.followups).mockResolvedValue([
      {
        id: "f1",
        customer_id: "c1",
        title: "请补合同（虚构验收）",
        status: "suggested",
        due_date: "",
        sources: [],
      },
    ]);
    render(
      <MemoryRouter initialEntries={["/customers?view=followups"]}>
        <CustomersPage />
      </MemoryRouter>,
    );
    await screen.findByText("请补合同（虚构验收）");
    expect(customersApi.editFollowup).not.toHaveBeenCalled();
    await user.click(
      screen.getByRole("button", { name: "customers.confirmFollowup" }),
    );
    expect(customersApi.editFollowup).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "customers.save" }));
    await waitFor(() =>
      expect(customersApi.editFollowup).toHaveBeenCalledWith(
        "f1",
        expect.objectContaining({ status: "pending", due_date: "" }),
      ),
    );
  });

  it("carries the explicit customer from the archive link and can clear it", async () => {
    const user = userEvent.setup();
    vi.mocked(customersApi.list).mockResolvedValue([customer]);
    const { container } = render(
      <MemoryRouter initialEntries={["/chat/a?customer=c1"]}>
        <CustomerSelector agentId="a" sessionId="t1" />
      </MemoryRouter>,
    );
    await screen.findByText("虚构甲公司");
    expect(selectedCustomer("a", "t1")).toBe("c1");
    await user.hover(screen.getByText("虚构甲公司"));
    const clear = container.querySelector<HTMLSpanElement>(".ant-select-clear");
    expect(clear).not.toBeNull();
    if (clear) await user.click(clear);
    expect(selectedCustomer("a", "t1")).toBeNull();
    expect(selectedCustomer("a", "other-thread")).toBeNull();
  });
});
