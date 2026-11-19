import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import CompanyAccountsPage from "./index";

const state = vi.hoisted(() => ({
  role: "admin",
  list: vi.fn(),
  t: (key: string) => key,
}));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: state.t }) }));
vi.mock("../../hooks/useCurrentUser", () => ({
  useCurrentUser: () => ({ id: 2, username: "viewer", role: state.role }),
}));
vi.mock("../../hooks/useServerTimezone", () => ({
  useServerTimezone: () => "Asia/Shanghai",
}));
vi.mock("../../hooks/useIsMobile", () => ({ useIsMobile: () => false }));
vi.mock("../../context/ThemeContext", () => ({
  useTheme: () => ({ isDark: false }),
}));
vi.mock("../../api/modules/companyAccounts", () => ({
  companyAccountsApi: { list: state.list, devices: () => Promise.resolve([]) },
}));
vi.mock("../CompanyModels", () => ({
  default: ({ initialAccountId }: { initialAccountId?: string }) => (
    <div>model-customer:{initialAccountId}</div>
  ),
}));
vi.mock("../CompanyContent", () => ({ default: () => null }));

beforeEach(() => {
  state.role = "admin";
  state.list.mockResolvedValue([
    {
      account_id: "registered",
      name: "Legacy company label",
      contact: "Historical contact",
      enabled: 1,
      expires_at: 2000000000,
      active: true,
      seat_count: 1,
      license_type: "trial",
      trial_expires_at: 2000000000,
      activated_at: null,
      members: [
        {
          member_id: "owner",
          user_id: 2,
          username: "customer-login",
          display_name: null,
          kind: "owner",
          enabled: 1,
          seat: 1,
        },
      ],
    },
  ]);
});

it("lets the company operator select registered logins without asking them to create a customer", async () => {
  render(
    <MemoryRouter>
      <CompanyAccountsPage />
    </MemoryRouter>,
  );
  const row = await screen.findByRole("button", { name: /customer-login/ });
  expect(screen.getByText("companyAccounts.approvalHint")).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "companyAccounts.newCustomer" }),
  ).not.toBeInTheDocument();
  expect(screen.queryByText("Legacy company label")).not.toBeInTheDocument();
  fireEvent.click(row);
  expect(
    await screen.findByRole("button", { name: "companyAccounts.activate" }),
  ).toBeInTheDocument();
});

it("takes ordinary customers directly to their own authorization without operator controls", async () => {
  state.role = "user";
  render(
    <MemoryRouter>
      <CompanyAccountsPage />
    </MemoryRouter>,
  );
  expect(
    await screen.findByRole("heading", { name: "customer-login" }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("heading", { name: "companyAccounts.myAccount" }),
  ).toBeInTheDocument();
  expect(screen.getByText("companyAccounts.customerHint")).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "companyAccounts.activate" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByLabelText("companyAccounts.statusFilter"),
  ).not.toBeInTheDocument();
});

it("shows a restored customer's pending key task and opens that customer's model configuration", async () => {
  const [account] = await state.list();
  state.list.mockResolvedValue([
    { ...account, model_restoration_task: "allocate_key" },
  ]);
  render(
    <MemoryRouter>
      <CompanyAccountsPage />
    </MemoryRouter>,
  );
  fireEvent.click(
    await screen.findByRole("button", { name: /customer-login/ }),
  );
  expect(
    screen.getAllByText("companyAccounts.restoration_allocate_key").length,
  ).toBeGreaterThan(0);
  fireEvent.click(
    screen.getByRole("button", {
      name: "companyAccounts.openModelRestoration",
    }),
  );
  expect(
    await screen.findByText("model-customer:registered"),
  ).toBeInTheDocument();
});
