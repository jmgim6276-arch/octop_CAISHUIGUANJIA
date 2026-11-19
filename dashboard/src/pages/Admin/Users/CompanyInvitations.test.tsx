import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import {
  companyMembershipApi,
  type CreatedInvitation,
} from "../../../api/modules/companyMembership";
import CompanyInvitations from "./CompanyInvitations";
vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t }) };
});
vi.mock("../../../api/modules/companyMembership", () => ({
  companyMembershipApi: {
    invitations: vi.fn(),
    invite: vi.fn(),
    revoke: vi.fn(),
  },
}));
vi.mock("../../../hooks/useServerTimezone", () => ({
  useServerTimezone: () => "Asia/Shanghai",
}));
const created: CreatedInvitation = {
  invite_id: "inv-1",
  token: "opaque-invitation",
  invitation_url:
    "https://company.example/company-invite#token=opaque-invitation",
  expires_at: 2000000000,
};
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(companyMembershipApi.invitations)
    .mockReset()
    .mockResolvedValue({ invitations: [] });
  vi.mocked(companyMembershipApi.invite).mockReset().mockResolvedValue(created);
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText: vi.fn().mockResolvedValue(undefined) },
  });
});
it("creates a phone-bound personal invitation and copies the returned HTTPS link", async () => {
  render(<CompanyInvitations />);
  fireEvent.click(
    screen.getByRole("button", { name: "companyMembership.newInvitation" }),
  );
  fireEvent.change(screen.getByLabelText("companyMembership.phone"), {
    target: { value: "13800000001" },
  });
  fireEvent.click(
    screen.getByRole("button", {
      name: "companyMembership.generateInvitation",
    }),
  );
  await waitFor(() =>
    expect(companyMembershipApi.invite).toHaveBeenCalledExactlyOnceWith(
      "13800000001",
      undefined,
    ),
  );
  await screen.findByLabelText("companyMembership.invitationLink");
  fireEvent.click(
    screen.getByRole("button", { name: "companyMembership.copyLink" }),
  );
  await screen.findByRole("button", { name: "companyMembership.copied" });
  expect(navigator.clipboard.writeText).toHaveBeenCalledWith(
    created.invitation_url,
  );
  expect(document.querySelector('input[type="password"]')).toBeNull();
});
it("keeps the assigned username and phone after a failed company-created invitation", async () => {
  vi.mocked(companyMembershipApi.invite).mockRejectedValueOnce(
    new Error("offline"),
  );
  render(<CompanyInvitations />);
  fireEvent.click(
    screen.getByRole("button", { name: "companyMembership.newInvitation" }),
  );
  fireEvent.click(screen.getByLabelText("companyMembership.createManaged"));
  fireEvent.change(screen.getByLabelText("companyMembership.phone"), {
    target: { value: "13800000002" },
  });
  fireEvent.change(
    screen.getByLabelText("companyMembership.assignedUsername"),
    { target: { value: "new-member" } },
  );
  fireEvent.click(
    screen.getByRole("button", {
      name: "companyMembership.generateInvitation",
    }),
  );
  await screen.findByRole("alert");
  expect(companyMembershipApi.invite).toHaveBeenCalledWith(
    "13800000002",
    "new-member",
  );
  expect(
    screen.getByLabelText("companyMembership.assignedUsername"),
  ).toHaveValue("new-member");
  expect(screen.getByLabelText("companyMembership.phone")).toHaveValue(
    "13800000002",
  );
});
it("requires confirmation before revoking the chosen invitation", async () => {
  vi.mocked(companyMembershipApi.invitations).mockResolvedValue({
    invitations: [
      {
        invite_id: "inv-1",
        created_at: 1900000000,
        expires_at: 2000000000,
        state: "invited",
        identity_origin: "personal",
        requested_username: null,
        accepted_username: null,
        inviter_username: "owner",
      },
    ],
  });
  render(<CompanyInvitations />);
  fireEvent.click(
    await screen.findByRole("button", { name: "companyMembership.revoke" }),
  );
  expect(companyMembershipApi.revoke).not.toHaveBeenCalled();
  fireEvent.click(await screen.findByRole("button", { name: "OK" }));
  await waitFor(() =>
    expect(companyMembershipApi.revoke).toHaveBeenCalledExactlyOnceWith(
      "inv-1",
    ),
  );
});
