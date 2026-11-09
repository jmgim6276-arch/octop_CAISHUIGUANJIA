import { request } from "../request";

export interface UpdateStatus {
  installed_version: string | null;
  latest: { version: string; size: number; notes: string } | null;
  receipt_pending: boolean;
}

export const contentUpdatesApi = {
  check: () => request<UpdateStatus>("/content-updates"),
  install: (version: string) =>
    request<{
      version: string;
      experts: number;
      personal_copies: number;
      receipt_pending: boolean;
    }>("/content-updates/install", {
      method: "POST",
      body: JSON.stringify({ version }),
    }),
};
