import { request, requestBlob } from "../request";

export type MemberRole = "member" | "admin";
export type MemberOrigin = "personal" | "company_created" | "unknown";
export interface MembershipState {
  pending_invitation?: {
    invite_id: string;
    accepted_at: number;
    target_account_id: string;
    customer_name: string;
  } | null;
  activation_request?: {
    requested_at: number;
    resolved_at: number | null;
    requested_by_username: string;
  } | null;
  user_id: number;
  account_id: string;
  independent_account_id: string | null;
  kind: "owner" | "member";
  member_role: MemberRole;
  origin: MemberOrigin;
  membership_version: number;
  phone_verified: boolean;
  online_tasks: number;
  unknown_devices: number;
  password_reset_requested_at: number | null;
  ownership_requests: {
    transfer_id: string;
    source_user_id: number;
    target_user_id: number;
    source_username: string;
    target_username: string;
    expires_at: number;
  }[];
}
export interface ManagedMember {
  user_id: number;
  member_id: string;
  username: string;
  display_name: string | null;
  kind: "owner" | "member";
  member_role: MemberRole;
  enabled: number;
  origin: MemberOrigin;
  last_seen: number | null;
  active_sessions: number;
}
export interface ManagedInvitation {
  invite_id: string;
  created_at: number;
  expires_at: number;
  identity_origin: MemberOrigin;
  requested_username: string | null;
  state: "invited" | "accepted" | "completed" | "revoked" | "expired";
  inviter_username: string;
  accepted_username: string | null;
}
export interface CreatedInvitation {
  invitation_url: string | null;
  invite_id: string;
  token: string;
  expires_at: number;
}
export interface InvitationPreview {
  state?: "invited" | "accepted";
  identity_origin: MemberOrigin;
  requested_username: string | null;
  customer_name: string;
  owner_username: string | null;
  software_expires_at: number;
  invitation_expires_at: number;
}
export interface InvitedRegistration {
  token: string;
  username: string;
  password: string;
  phone: string;
  challenge_id: string;
  sms_code: string;
}
const act = <T>(body: object) =>
  request<T>("/company-members/membership", {
    method: "POST",
    body: JSON.stringify(body),
  });
export const companyMembershipApi = {
  resetOwnPassword: (body: {
    username: string;
    phone: string;
    challenge_id: string;
    sms_code: string;
    new_password: string;
  }) =>
    request<void>("/auth/company-password-reset", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  exportPersonalRecords: () => requestBlob("/company-members/personal-export"),
  savePersonalRecords: () =>
    request<{ filename: string; path: string }>(
      "/company-members/personal-export/local",
      { method: "POST" },
    ),
  cancelInvitation: (invite_id: string) =>
    act({ action: "cancel-invitation", invite_id }),
  resumeInvitation: (
    invite_id: string,
    archive_confirmed: boolean,
    offline_confirmed: boolean,
  ) =>
    act<{
      state:
        | "completed"
        | "waiting_for_tasks"
        | "offline_confirmation_required";
    }>({
      action: "resume-invitation",
      invite_id,
      archive_confirmed,
      offline_confirmed,
    }),
  requestActivation: () => act({ action: "request-activation" }),
  acceptOwnership: (transfer_id: string) =>
    act<{ state: "completed" }>({ action: "ownership-accept", transfer_id }),
  exit: (
    change_id: string,
    expected_version: number,
    offline_confirmed: boolean,
  ) =>
    act<{
      state:
        | "completed"
        | "waiting_for_tasks"
        | "offline_confirmation_required";
    }>({ action: "exit", change_id, expected_version, offline_confirmed }),
  bindPhone: (phone: string, challenge_id: string, sms_code: string) =>
    act({ action: "phone", phone, challenge_id, sms_code }),
  accept: (token: string) =>
    act<{ state: "accepted" | "completed" }>({ action: "accept", token }),
  transfer: (
    token: string,
    archive_confirmed: boolean,
    offline_confirmed: boolean,
  ) =>
    act<{
      state:
        | "completed"
        | "waiting_for_tasks"
        | "offline_confirmation_required";
      online_tasks?: number;
      unknown_devices?: number;
    }>({ action: "transfer", token, archive_confirmed, offline_confirmed }),
  registerInvitation: (body: InvitedRegistration, client: boolean) =>
    request<{ username: string; user_id: number }>(
      client
        ? "/auth/company-invitation/register"
        : "/company-auth/invitation/register",
      { method: "POST", body: JSON.stringify(body) },
    ),
  preview: (token: string, client: boolean) =>
    request<InvitationPreview>(
      client
        ? "/auth/company-invitation/preview"
        : "/company-auth/invitation/preview",
      { method: "POST", body: JSON.stringify({ token }) },
    ),
  state: () => act<MembershipState>({ action: "state" }),
  members: () => act<{ members: ManagedMember[] }>({ action: "members" }),
  invitations: () =>
    act<{ invitations: ManagedInvitation[] }>({ action: "invitations" }),
  invite: (phone: string, username?: string) =>
    act<CreatedInvitation>(
      username
        ? { action: "create-member", phone, username }
        : { action: "invite", phone },
    ),
  revoke: (invite_id: string) =>
    act({ action: "revoke-invitation", invite_id }),
  setEnabled: (user_id: number, enabled: boolean) =>
    act({ action: "enable", user_id, enabled }),
  setRole: (user_id: number, role: MemberRole) =>
    act({ action: "role", user_id, role }),
  passwordNotice: (user_id: number) =>
    act({ action: "password-notice", user_id }),
  requestOwnership: (user_id: number) =>
    act({ action: "ownership-request", user_id }),
};
