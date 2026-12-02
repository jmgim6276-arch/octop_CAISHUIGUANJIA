import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import {
  companyAccountsApi,
  type CompanyAccount,
} from "../../api/modules/companyAccounts";
import AccountForms from "./AccountForms";

vi.mock("../../api/modules/companyAccounts", () => ({
  companyAccountsApi: { update: vi.fn() },
}));

const account: CompanyAccount = {
  account_id: "registered",
  name: "Historical company label",
  contact: "Historical contact",
  enabled: 0,
  active: false,
  expires_at: 1,
  license_type: "trial",
  trial_expires_at: 1,
  activated_at: null,
  seat_count: 1,
  members: [
    {
      member_id: "owner",
      user_id: 2,
      username: "registered-login",
      display_name: null,
      kind: "owner",
      enabled: 1,
      seat: 1,
    },
  ],
};

beforeEach(() => vi.clearAllMocks());

it("requires identity evidence for operator password recovery", async () => {
  const memberApi = {
    addMember: vi.fn(),
    resetPassword: vi.fn().mockResolvedValue(undefined),
  };
  const onSaved = vi.fn().mockResolvedValue(undefined);
  render(
    <AccountForms
      operation={{ kind: "reset", account, member: account.members[0] }}
      zone="Asia/Shanghai"
      memberApi={memberApi}
      onClose={vi.fn()}
      onSaved={onSaved}
    />,
  );
  fireEvent.change(screen.getByLabelText("companyAccounts.newPassword"), {
    target: { value: "RecoveryFixture819!" },
  });
  fireEvent.change(screen.getByLabelText("companyAccounts.confirmPassword"), {
    target: { value: "RecoveryFixture819!" },
  });
  const save = screen.getByRole("button", { name: "companyAccounts.save" });
  fireEvent.click(save);
  await screen.findByText("companyMembership.evidenceLength");
  expect(memberApi.resetPassword).not.toHaveBeenCalled();
  fireEvent.change(
    screen.getByLabelText("companyMembership.verificationEvidence"),
    { target: { value: " Original purchase record and identity verified. " } },
  );
  fireEvent.click(save);
  await waitFor(() =>
    expect(memberApi.resetPassword).toHaveBeenCalledExactlyOnceWith(
      "registered",
      "owner",
      "RecoveryFixture819!",
      "Original purchase record and identity verified.",
    ),
  );
  expect(onSaved).toHaveBeenCalledWith(false);
});

it("activates an existing login using only expiry and entitlement, without creating credentials", async () => {
  vi.mocked(companyAccountsApi.update).mockResolvedValue();
  const onSaved = vi.fn().mockResolvedValue(undefined);
  render(
    <AccountForms
      operation={{ kind: "edit", account }}
      zone="Asia/Shanghai"
      onClose={vi.fn()}
      onSaved={onSaved}
    />,
  );
  expect(screen.getByText(/registered-login/)).toBeInTheDocument();
  expect(
    screen.queryByLabelText("companyAccounts.customerName"),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByLabelText("companyAccounts.contact"),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByLabelText("companyAccounts.newPassword"),
  ).not.toBeInTheDocument();
  const expiry = screen.getByLabelText("companyAccounts.expiryZone");
  fireEvent.change(expiry, { target: { value: "2030-12-31T23:59" } });
  fireEvent.click(
    screen.getByRole("button", { name: "companyAccounts.saveAuthorization" }),
  );
  await waitFor(() =>
    expect(companyAccountsApi.update).toHaveBeenCalledWith("registered", {
      expires_at: Date.parse("2030-12-31T23:59:00+08:00") / 1000,
      enabled: true,
      activate: true,
    }),
  );
  expect(onSaved).toHaveBeenCalledWith(false);
});

it("rejects past expiry and leaves a failed activation open for retry", async () => {
  vi.mocked(companyAccountsApi.update).mockRejectedValue(new Error("offline"));
  const onSaved = vi.fn();
  render(
    <AccountForms
      operation={{ kind: "edit", account }}
      zone="Asia/Shanghai"
      onClose={vi.fn()}
      onSaved={onSaved}
    />,
  );
  const expiry = screen.getByLabelText("companyAccounts.expiryZone");
  fireEvent.change(expiry, { target: { value: "2000-01-01T00:00" } });
  const save = screen.getByRole("button", {
    name: "companyAccounts.saveAuthorization",
  });
  fireEvent.click(save);
  await screen.findByRole("alert");
  expect(companyAccountsApi.update).not.toHaveBeenCalled();
  fireEvent.change(expiry, { target: { value: "2030-12-31T23:59" } });
  fireEvent.click(save);
  await waitFor(() => expect(companyAccountsApi.update).toHaveBeenCalledOnce());
  expect(onSaved).not.toHaveBeenCalled();
  expect(screen.getByRole("dialog")).toBeInTheDocument();
});

it("creates a cross-device member through the client member API", async () => {
  const memberApi = {
    addMember: vi.fn().mockResolvedValue(account),
    resetPassword: vi.fn(),
  };
  const onSaved = vi.fn().mockResolvedValue(undefined);
  render(
    <AccountForms
      operation={{ kind: "member", account }}
      zone="Asia/Shanghai"
      memberApi={memberApi}
      onClose={vi.fn()}
      onSaved={onSaved}
    />,
  );
  fireEvent.change(screen.getByLabelText("companyAccounts.username"), {
    target: { value: "new-member" },
  });
  fireEvent.change(screen.getByLabelText("companyAccounts.newPassword"), {
    target: { value: "FictionalSecure617!" },
  });
  fireEvent.change(screen.getByLabelText("companyAccounts.confirmPassword"), {
    target: { value: "FictionalSecure617!" },
  });
  fireEvent.click(screen.getByRole("button", { name: "companyAccounts.save" }));
  await waitFor(() =>
    expect(memberApi.addMember).toHaveBeenCalledWith("registered", {
      username: "new-member",
      display_name: "",
      password: "FictionalSecure617!",
    }),
  );
  expect(onSaved).toHaveBeenCalledWith(false);
  expect(companyAccountsApi.update).not.toHaveBeenCalled();
});
