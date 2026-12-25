import { request } from "../request";

export interface UpdateStatus {
  installed_version: string | null;
  latest: { version: string; size: number; notes: string } | null;
  receipt_pending: boolean;
}

export interface ContentItemChange {
  kind: "skill" | "package" | "expert";
  id: string;
  /** Local package ID or runtime slug from the installed projection. */
  ui_id: string;
  name: string;
  change: "added" | "updated" | "removed";
  reasons: ("metadata" | "files" | "members" | "dependencies")[];
  package_ids: string[];
}

export interface ContentChanges {
  from_version: string | null;
  to_version: string;
  items: ContentItemChange[];
}

export interface ContentHistory {
  installed_version: string | null;
  releases: { version: string; size: number; notes: string }[];
  next_before: string | null;
}

export interface RestoreResult {
  version: string;
  experts: number;
  personal_copies: number;
  retained_experts: number;
  receipt_pending: boolean;
}

export const contentUpdatesApi = {
  check: () => request<UpdateStatus>("/content-updates", { cache: "no-store" }),
  changes: (version: string) =>
    request<ContentChanges>(
      `/content-updates/changes?version=${encodeURIComponent(version)}`,
      { cache: "no-store" },
    ),
  history: (before?: string) =>
    request<ContentHistory>(
      `/content-updates/history${
        before ? `?before=${encodeURIComponent(before)}` : ""
      }`,
    ),
  restore: (version: string, expectedCurrentVersion: string) =>
    request<RestoreResult>("/content-updates/restore", {
      method: "POST",
      body: JSON.stringify({
        version,
        expected_current_version: expectedCurrentVersion,
      }),
    }),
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
