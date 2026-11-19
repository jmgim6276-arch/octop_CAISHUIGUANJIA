import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import {
  companyMembershipApi,
  type MembershipState,
  type ManagedMember,
} from "../../../api/modules/companyMembership";
import CompanyMembers from "./CompanyMembers";
vi.mock("./CompanyInvitations", () => ({ default: () => null }));
vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t }) };
});
vi.mock("../../../api/modules/companyMembership", () => ({
  companyMembershipApi: {
    state: vi.fn(),
    members: vi.fn(),
    setEnabled: vi.fn(),
    passwordNotice: vi.fn(),
    setRole: vi.fn(),
    requestOwnership: vi.fn(),
  },
}));
vi.mock("../../../hooks/useServerTimezone", () => ({
  useServerTimezone: () => "Asia/Shanghai",
}));
const state: MembershipState = {
  user_id: 1,
  account_id: "customer-a",
  kind: "owner",
  member_role: "member",
  origin: "personal",
  independent_account_id: null,
  membership_version: 0,
  phone_verified: true,
  online_tasks: 0,
  unknown_devices: 0,
  password_reset_requested_at: null,
  ownership_requests: [],
};
const members: ManagedMember[] = [
  {
    user_id: 1,
    member_id: "owner",
    username: "owner-login",
    display_name: null,
    kind: "owner",
    member_role: "member",
    enabled: 1,
    origin: "personal",
    active_sessions: 1,
    last_seen: null,
  },
  {
    user_id: 2,
    member_id: "member",
    username: "member-login",
    display_name: null,
    kind: "member",
    member_role: "member",
    enabled: 1,
    origin: "company_created",
    active_sessions: 0,
    last_seen: null,
  },
];
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(companyMembershipApi.state).mockReset();
  vi.mocked(companyMembershipApi.members).mockReset();
  vi.mocked(companyMembershipApi.state).mockResolvedValue(state);
  vi.mocked(companyMembershipApi.members).mockResolvedValue({ members });
});
it("changes only the selected cloud member after confirmation", async () => {
  render(<CompanyMembers />);
  fireEvent.click(
    await screen.findByRole("button", { name: "companyAccounts.disable" }),
  );
  expect(companyMembershipApi.setEnabled).not.toHaveBeenCalled();
  fireEvent.click(await screen.findByRole("button", { name: "OK" }));
  await waitFor(() =>
    expect(companyMembershipApi.setEnabled).toHaveBeenCalledExactlyOnceWith(
      2,
      false,
    ),
  );
  await waitFor(() =>
    expect(companyMembershipApi.members).toHaveBeenCalledTimes(2),
  );
});
it("sends a reset notice without asking a manager for a password", async () => {
  render(<CompanyMembers />);
  fireEvent.click(
    await screen.findByRole("button", {
      name: "companyMembership.passwordNotice",
    }),
  );
  expect(document.querySelector('input[type="password"]')).toBeNull();
  fireEvent.click(await screen.findByRole("button", { name: "OK" }));
  await waitFor(() =>
    expect(companyMembershipApi.passwordNotice).toHaveBeenCalledExactlyOnceWith(
      2,
    ),
  );
});
it("member administrators cannot appoint administrators or change peers", async () => {
  vi.mocked(companyMembershipApi.state).mockResolvedValue({
    ...state,
    kind: "member",
    member_role: "admin",
  });
  vi.mocked(companyMembershipApi.members).mockResolvedValue({
    members: [
      ...members,
      {
        ...members[1],
        user_id: 3,
        member_id: "peer",
        username: "peer-admin",
        member_role: "admin",
      },
    ],
  });
  render(<CompanyMembers />);
  await screen.findByText("peer-admin");
  expect(
    screen.getAllByRole("button", { name: "companyMembership.passwordNotice" }),
  ).toHaveLength(1);
  expect(
    screen.queryByRole("button", { name: "companyMembership.makeAdmin" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", {
      name: "companyMembership.transferOwnership",
    }),
  ).not.toBeInTheDocument();
});
it("clears stale management actions after a refresh failure", async () => {
  render(<CompanyMembers />);
  await screen.findByText("member-login");
  vi.mocked(companyMembershipApi.state).mockRejectedValueOnce(
    new Error("offline"),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "companyAccounts.refresh" }),
  );
  await screen.findByRole("alert");
  expect(
    screen.queryByRole("button", { name: "companyAccounts.disable" }),
  ).not.toBeInTheDocument();
});
