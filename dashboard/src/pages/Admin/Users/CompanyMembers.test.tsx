import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import {
  companyMembersApi,
  type CompanyAccount,
} from "../../../api/modules/companyAccounts";
import CompanyMembers from "./CompanyMembers";

vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t }) };
});

vi.mock("../../../api/modules/companyAccounts", () => ({
  companyMembersApi: {
    current: vi.fn(),
    setEnabled: vi.fn(),
    addMember: vi.fn(),
    resetPassword: vi.fn(),
  },
}));
vi.mock("../../../hooks/useServerTimezone", () => ({
  useServerTimezone: () => "Asia/Shanghai",
}));

const account: CompanyAccount = {
  account_id: "customer-a",
  name: "Customer A",
  contact: "",
  enabled: 1,
  active: true,
  expires_at: 9999999999,
  license_type: "licensed",
  trial_expires_at: null,
  activated_at: 1,
  seat_count: 2,
  members: [
    {
      member_id: "owner",
      user_id: 1,
      username: "owner-login",
      display_name: null,
      kind: "owner",
      enabled: 1,
      seat: 1,
    },
    {
      member_id: "member-a",
      user_id: 2,
      username: "member-login",
      display_name: null,
      kind: "member",
      enabled: 1,
      seat: 2,
    },
  ],
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(companyMembersApi.current).mockReset();
});

it("only changes the selected cloud member after confirmation and refreshes the list", async () => {
  vi.mocked(companyMembersApi.current).mockResolvedValue(account);
  vi.mocked(companyMembersApi.setEnabled).mockResolvedValue();
  render(<CompanyMembers />);
  const disable = await screen.findByRole("button", {
    name: "companyAccounts.disable",
  });
  expect(
    screen.getAllByRole("button", { name: "companyAccounts.resetPassword" }),
  ).toHaveLength(1);
  fireEvent.click(disable);
  expect(companyMembersApi.setEnabled).not.toHaveBeenCalled();
  fireEvent.click(await screen.findByRole("button", { name: "OK" }));
  await waitFor(() =>
    expect(companyMembersApi.setEnabled).toHaveBeenCalledExactlyOnceWith(
      "member-a",
      false,
    ),
  );
  await waitFor(() =>
    expect(companyMembersApi.current).toHaveBeenCalledTimes(2),
  );
});

it("does not permit creating a member before a successful cloud account load", async () => {
  vi.mocked(companyMembersApi.current).mockRejectedValueOnce(
    new Error("offline"),
  );
  render(<CompanyMembers />);
  await screen.findByRole("alert");
  expect(
    screen.getByRole("button", { name: "companyAccounts.addMember" }),
  ).toBeDisabled();
  vi.mocked(companyMembersApi.current).mockResolvedValue(account);
  fireEvent.click(
    screen.getByRole("button", { name: "companyAccounts.refresh" }),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "companyAccounts.addMember" }),
    ).toBeEnabled(),
  );
  expect(companyMembersApi.addMember).not.toHaveBeenCalled();
});
