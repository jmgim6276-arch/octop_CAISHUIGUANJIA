import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { authApi } from "../../api/modules/auth";
import { clearAuthToken } from "../../api/request";
import {
  companyMembershipApi,
  type MembershipState,
} from "../../api/modules/companyMembership";
import ExistingMember from "./ExistingMember";
vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t }) };
});
vi.mock("../../api/request", () => ({
  clearAuthToken: vi.fn(),
  getAuthToken: () => "qa-local-session",
  setAuthToken: vi.fn(),
}));
vi.mock("../../api/modules/auth", () => ({
  authApi: { me: vi.fn(), getCaptcha: vi.fn(), login: vi.fn() },
}));
vi.mock("../../api/modules/companyMembership", () => ({
  companyMembershipApi: { state: vi.fn(), accept: vi.fn(), transfer: vi.fn() },
}));
const state: MembershipState = {
  user_id: 1,
  account_id: "source",
  kind: "owner",
  member_role: "member",
  origin: "personal",
  independent_account_id: null,
  membership_version: 0,
  phone_verified: true,
  online_tasks: 0,
  unknown_devices: 1,
  password_reset_requested_at: null,
  ownership_requests: [],
};
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(companyMembershipApi.state).mockResolvedValue(state);
  vi.mocked(authApi.me).mockResolvedValue({
    id: 1,
    username: "personal-qa",
    role: "user",
    display_name: null,
    locale: "zh",
  });
  vi.mocked(companyMembershipApi.accept).mockResolvedValue({
    state: "accepted",
  });
  vi.mocked(companyMembershipApi.transfer).mockReset();
});
it("requires acceptance, archive consent and separate offline confirmation, without automatic retries", async () => {
  vi.mocked(companyMembershipApi.transfer)
    .mockResolvedValueOnce({
      state: "offline_confirmation_required",
      unknown_devices: 1,
    })
    .mockResolvedValueOnce({ state: "waiting_for_tasks", online_tasks: 1 })
    .mockResolvedValueOnce({ state: "completed" });
  render(
    <MemoryRouter>
      <ExistingMember token="invitation-secret" />
    </MemoryRouter>,
  );
  const accept = await screen.findByRole("button", {
    name: "companyMembership.acceptInvitation",
  });
  expect(accept).toBeDisabled();
  fireEvent.click(
    screen.getByRole("checkbox", {
      name: "companyMembership.activationConsent",
    }),
  );
  fireEvent.click(accept);
  await waitFor(() =>
    expect(companyMembershipApi.accept).toHaveBeenCalledExactlyOnceWith(
      "invitation-secret",
    ),
  );
  const transfer = await screen.findByRole("button", {
    name: "companyMembership.confirmTransfer",
  });
  expect(transfer).toBeDisabled();
  fireEvent.click(
    screen.getByRole("checkbox", { name: "companyMembership.archiveConsent" }),
  );
  fireEvent.click(transfer);
  await screen.findByText(
    "companyMembership.transfer_offline_confirmation_required",
  );
  expect(transfer).toBeDisabled();
  expect(clearAuthToken).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("checkbox", { name: "companyMembership.offlineConsent" }),
  );
  fireEvent.click(transfer);
  await screen.findByText("companyMembership.transfer_waiting_for_tasks");
  expect(companyMembershipApi.transfer).toHaveBeenCalledTimes(2);
  fireEvent.click(transfer);
  await screen.findByText("companyMembership.transferDone");
  expect(vi.mocked(companyMembershipApi.transfer).mock.calls).toEqual([
    ["invitation-secret", true, false],
    ["invitation-secret", true, true],
    ["invitation-secret", true, false],
  ]);
  expect(clearAuthToken).toHaveBeenCalledExactlyOnceWith();
});
it("does not offer transfer for a company-created identity", async () => {
  vi.mocked(companyMembershipApi.state).mockResolvedValue({
    ...state,
    origin: "company_created",
  });
  render(
    <MemoryRouter>
      <ExistingMember token="invitation-secret" />
    </MemoryRouter>,
  );
  await screen.findByText("companyMembership.personalOriginRequired");
  fireEvent.click(
    screen.getByRole("checkbox", {
      name: "companyMembership.activationConsent",
    }),
  );
  expect(
    screen.getByRole("button", { name: "companyMembership.acceptInvitation" }),
  ).toBeDisabled();
  expect(companyMembershipApi.accept).not.toHaveBeenCalled();
});
