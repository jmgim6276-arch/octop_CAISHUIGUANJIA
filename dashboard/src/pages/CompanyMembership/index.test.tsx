import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import {
  companyMembershipApi,
  type MembershipState,
} from "../../api/modules/companyMembership";
import { clearAuthToken } from "../../api/request";
import { authApi } from "../../api/modules/auth";
import CompanyMembershipPage from "./index";
vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t }) };
});
vi.mock("../../api/modules/companyMembership", () => ({
  companyMembershipApi: {
    state: vi.fn(),
    exit: vi.fn(),
    acceptOwnership: vi.fn(),
    requestActivation: vi.fn(),
  },
}));
vi.mock("../../api/request", () => ({ clearAuthToken: vi.fn() }));
vi.mock("../../api/modules/auth", () => ({
  authApi: { me: vi.fn(), logout: vi.fn() },
}));
vi.mock("../../hooks/useCurrentUser", () => ({
  useCurrentUser: () => ({ company_auth_mode: "client", username: "personal" }),
}));
vi.mock("../../hooks/useServerTimezone", () => ({
  useServerTimezone: () => "Asia/Shanghai",
}));
vi.mock("../../layouts/PageShell", () => ({
  default: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
}));
const state: MembershipState = {
  user_id: 2,
  account_id: "team",
  independent_account_id: "original",
  kind: "member",
  member_role: "member",
  origin: "personal",
  membership_version: 4,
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
    id: 2,
    username: "personal",
    display_name: null,
    role: "user",
    locale: "zh",
    company_auth_mode: "client",
    company_account: {
      account_name: "Team",
      expires_at: 1,
      kind: "member",
      access: "full",
    },
  });
  vi.mocked(companyMembershipApi.exit).mockReset();
});
const mount = () =>
  render(
    <MemoryRouter>
      <CompanyMembershipPage />
    </MemoryRouter>,
  );

it("shows restricted status and refreshes entitlement after activation without exposing ownership actions", async () => {
  const full = {
    id: 2,
    username: "personal",
    display_name: null,
    role: "user",
    locale: "zh",
    company_auth_mode: "client" as const,
    company_account: {
      account_name: "Team",
      expires_at: 1,
      kind: "member" as const,
      access: "full" as const,
    },
  };
  vi.mocked(authApi.me)
    .mockResolvedValueOnce({
      ...full,
      company_account: { ...full.company_account, access: "restricted" },
    })
    .mockResolvedValueOnce(full);
  vi.mocked(companyMembershipApi.state).mockResolvedValue({
    ...state,
    ownership_requests: [
      {
        transfer_id: "incoming",
        source_user_id: 3,
        target_user_id: 2,
        source_username: "owner",
        target_username: "personal",
        expires_at: 2000000000,
      },
    ],
  });
  mount();
  await screen.findByText("companyMembership.restrictedHint");
  expect(
    screen.queryByRole("button", { name: "companyMembership.returnWorkspace" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "companyMembership.acceptOwnership" }),
  ).not.toBeInTheDocument();
  fireEvent.click(
    screen.getByRole("button", { name: "companyAccounts.refresh" }),
  );
  await screen.findByRole("button", {
    name: "companyMembership.returnWorkspace",
  });
  expect(
    screen.queryByText("companyMembership.restrictedHint"),
  ).not.toBeInTheDocument();
});
it("submits activation explicitly and replaces the button with pending status", async () => {
  vi.mocked(authApi.me).mockResolvedValue({
    id: 2,
    username: "personal",
    display_name: null,
    role: "user",
    locale: "zh",
    company_auth_mode: "client",
    company_account: {
      account_name: "Team",
      expires_at: 1,
      kind: "member",
      access: "restricted",
    },
  });
  vi.mocked(companyMembershipApi.state)
    .mockResolvedValueOnce(state)
    .mockResolvedValue({
      ...state,
      activation_request: {
        requested_at: 100,
        resolved_at: null,
        requested_by_username: "personal",
      },
    });
  vi.mocked(companyMembershipApi.requestActivation).mockResolvedValue({});
  mount();
  const button = await screen.findByRole("button", {
    name: "companyMembership.requestActivation",
  });
  await waitFor(() => expect(button).toBeEnabled());
  expect(companyMembershipApi.requestActivation).not.toHaveBeenCalled();
  fireEvent.click(button);
  await screen.findByText("companyMembership.activationPending");
  expect(companyMembershipApi.requestActivation).toHaveBeenCalledTimes(1);
  expect(
    screen.queryByRole("button", {
      name: "companyMembership.requestActivation",
    }),
  ).not.toBeInTheDocument();
});

it("requires explicit exit and offline consent, retaining one idempotency key across manual retries", async () => {
  vi.mocked(companyMembershipApi.exit)
    .mockResolvedValueOnce({ state: "offline_confirmation_required" })
    .mockResolvedValueOnce({ state: "waiting_for_tasks" })
    .mockResolvedValueOnce({ state: "completed" });
  mount();
  const exit = await screen.findByRole("button", {
    name: "companyMembership.exitCompany",
  });
  expect(exit).toBeDisabled();
  fireEvent.click(
    screen.getByRole("checkbox", { name: "companyMembership.exitConsent" }),
  );
  fireEvent.click(exit);
  await screen.findByText(
    "companyMembership.transfer_offline_confirmation_required",
  );
  expect(exit).toBeDisabled();
  expect(companyMembershipApi.exit).toHaveBeenCalledTimes(1);
  fireEvent.click(
    screen.getByRole("checkbox", { name: "companyMembership.offlineConsent" }),
  );
  fireEvent.click(exit);
  await screen.findByText("companyMembership.transfer_waiting_for_tasks");
  expect(companyMembershipApi.exit).toHaveBeenCalledTimes(2);
  await waitFor(() => expect(exit).toBeEnabled());
  fireEvent.click(exit);
  await screen.findByText("companyMembership.changeCompleted");
  const calls = vi.mocked(companyMembershipApi.exit).mock.calls;
  expect(calls[0]).toEqual([expect.any(String), 4, false]);
  expect(calls[1]).toEqual([calls[0][0], 4, true]);
  expect(calls[2]).toEqual([calls[0][0], 4, true]);
  expect(clearAuthToken).toHaveBeenCalledTimes(1);
});
it("does not offer exit for company-created accounts or acceptance of outgoing requests", async () => {
  vi.mocked(companyMembershipApi.state).mockResolvedValue({
    ...state,
    origin: "company_created",
    ownership_requests: [
      {
        transfer_id: "outgoing",
        source_user_id: 2,
        target_user_id: 3,
        source_username: "me",
        target_username: "other",
        expires_at: 2000000000,
      },
    ],
  });
  mount();
  await screen.findByText("companyMembership.exitUnavailable");
  expect(
    screen.queryByRole("button", { name: "companyMembership.exitCompany" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "companyMembership.acceptOwnership" }),
  ).not.toBeInTheDocument();
});
it("accepts an incoming ownership request only after confirmation and asks for a fresh login", async () => {
  vi.mocked(companyMembershipApi.state).mockResolvedValue({
    ...state,
    ownership_requests: [
      {
        transfer_id: "incoming",
        source_user_id: 3,
        target_user_id: 2,
        source_username: "owner",
        target_username: "me",
        expires_at: 2000000000,
      },
    ],
  });
  vi.mocked(companyMembershipApi.acceptOwnership).mockResolvedValue({
    state: "completed",
  });
  mount();
  fireEvent.click(
    await screen.findByRole("button", {
      name: "companyMembership.acceptOwnership",
    }),
  );
  expect(companyMembershipApi.acceptOwnership).not.toHaveBeenCalled();
  fireEvent.click(await screen.findByRole("button", { name: "OK" }));
  await screen.findByText("companyMembership.changeCompleted");
  expect(companyMembershipApi.acceptOwnership).toHaveBeenCalledExactlyOnceWith(
    "incoming",
  );
  expect(clearAuthToken).toHaveBeenCalledTimes(1);
});

it("shows a manager reset notice as a self-service action without exposing a password", async () => {
  vi.mocked(companyMembershipApi.state).mockResolvedValue({
    ...state,
    password_reset_requested_at: 123,
  });
  mount();
  expect(
    await screen.findByText("companyMembership.passwordResetNotice"),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "companyMembership.resetOwnPassword" }),
  ).toBeEnabled();
  expect(
    screen.queryByLabelText("companyMembership.resetNewPassword"),
  ).not.toBeInTheDocument();
});
