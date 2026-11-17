import { request } from "../request";

export interface CompanyMember {
  member_id: string;
  user_id: number;
  username: string;
  display_name: string | null;
  kind: "owner" | "member";
  enabled: number;
  seat: number | null;
}
export interface CompanyAccount {
  account_id: string;
  name: string;
  contact: string;
  enabled: number;
  expires_at: number;
  active: boolean;
  seat_count: number;
  members: CompanyMember[];
  license_type: "trial" | "licensed";
  trial_expires_at: number | null;
  activated_at: number | null;
}
export interface CompanyDevice {
  session_id: string;
  member_id: string;
  username: string;
  device_name: string;
  created_at: number;
  last_seen: number;
  expires_at: number;
  revoked_at: number | null;
}
export interface MemberDraft {
  username: string;
  display_name: string;
  password: string;
}
export interface AccountUpdate {
  name?: string;
  contact?: string;
  expires_at: number;
  enabled: boolean;
  activate?: boolean;
}
const path = (id: string) => `/company-accounts/${encodeURIComponent(id)}`;
const json = (method: string, body: unknown) => ({
  method,
  body: JSON.stringify(body),
});
export const companyAccountsApi = {
  list: () => request<CompanyAccount[]>("/company-accounts"),
  create: (
    body: MemberDraft & { name: string; contact?: string; expires_at: number },
  ) => request<CompanyAccount>("/company-accounts", json("POST", body)),
  update: (id: string, body: AccountUpdate) =>
    request<void>(path(id), json("PATCH", body)),
  addMember: (id: string, body: MemberDraft) =>
    request<CompanyAccount>(`${path(id)}/members`, json("POST", body)),
  setMemberEnabled: (id: string, mid: string, enabled: boolean) =>
    request<void>(
      `${path(id)}/members/${encodeURIComponent(mid)}`,
      json("PATCH", { enabled }),
    ),
  resetPassword: (id: string, mid: string, new_password: string) =>
    request<void>(
      `${path(id)}/members/${encodeURIComponent(mid)}/password`,
      json("POST", { new_password }),
    ),
  devices: (id: string) => request<CompanyDevice[]>(`${path(id)}/sessions`),
  revoke: (id: string, sid: string) =>
    request<void>(`${path(id)}/sessions/${encodeURIComponent(sid)}`, {
      method: "DELETE",
    }),
};

export const companyMembersApi = {
  current: () => request<CompanyAccount>("/company-members"),
  addMember: (_id: string, body: MemberDraft) =>
    request<CompanyAccount>("/company-members", json("POST", body)),
  resetPassword: (_id: string, member_id: string, new_password: string) =>
    request<void>(
      "/company-members/password",
      json("POST", { member_id, new_password }),
    ),
  setEnabled: (member_id: string, enabled: boolean) =>
    request<void>("/company-members", json("PATCH", { member_id, enabled })),
};
