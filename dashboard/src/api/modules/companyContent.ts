import { request } from "../request";
import type { ContentItemChange } from "./contentUpdates";

export interface ContentSkill {
  id: string;
  name: string;
  description: string;
  runtime_slug: string;
  resource_mounts: string[];
}
export interface ContentPackage {
  id: string;
  name: string;
  description: string;
  skills: string[];
}
export interface ContentExpert {
  id: string;
  name: string;
  description: string;
  icon_name: string;
  color: string;
  packages: string[];
  skills: string[];
  assets: { source: string; target: string }[];
  required_capabilities: string[];
}
export interface ContentCatalog {
  format: 1;
  version: string;
  min_app_version: string;
  skills: ContentSkill[];
  packages: ContentPackage[];
  experts: ContentExpert[];
  files: Record<string, { sha256: string; size: number }>;
}
export interface ContentDraft {
  id: string;
  revision: string;
  version: string;
  updated_at: number;
}
export interface ContentDetail extends ContentDraft {
  catalog: ContentCatalog;
}
export interface ContentRelease {
  version: string;
  status: "test" | "stable" | "withdrawn";
  notes: string;
  created_at: number;
}
export interface ContentReceipt {
  account_id: string;
  member_id: string;
  session_id: string;
  account_name: string;
  username: string;
  device_name: string;
  version: string;
  status: string;
  error_code: string;
  updated_at: number;
}
export interface ContentOverview {
  pilots?: Record<string, string[]>;
  sequence: number;
  channels: Record<string, string | null>;
  drafts: ContentDraft[];
  releases: ContentRelease[];
  receipts: ContentReceipt[];
}
export interface ContentPreview {
  items?: ContentItemChange[];
  version: string;
  previous_version: string | null;
  skills: number;
  packages: number;
  experts: number;
  added: string[];
  removed: string[];
  changed: string[];
  metadata_changed: boolean;
}
export interface ContentText {
  path: string;
  text: string;
  revision: string;
}
const path = (id: string) => `/content-admin/drafts/${encodeURIComponent(id)}`;
const json = (method: string, body: unknown) => ({
  method,
  body: JSON.stringify(body),
});
export const companyContentApi = {
  overview: () => request<ContentOverview>("/content-admin"),
  import: (file: File) =>
    request<ContentDraft>("/content-admin/drafts", {
      method: "POST",
      headers: { "Content-Type": "application/zip" },
      body: file,
    }),
  draft: (id: string) => request<ContentDetail>(path(id)),
  save: (draft: ContentDetail, catalog: ContentCatalog) =>
    request<ContentDraft>(
      path(draft.id),
      json("PUT", { revision: draft.revision, catalog }),
    ),
  file: (id: string, file: string) =>
    request<ContentText>(`${path(id)}/file?path=${encodeURIComponent(file)}`),
  saveFile: (id: string, file: ContentText) =>
    request<ContentDraft>(`${path(id)}/file`, json("PUT", file)),
  saveExpert: (draft: ContentDetail, expert: ContentExpert) =>
    request<ContentDraft>(
      `${path(draft.id)}/experts/${encodeURIComponent(expert.id)}`,
      json("PUT", {
        revision: draft.revision,
        name: expert.name,
        description: expert.description,
        icon_name: expert.icon_name,
        packages: expert.packages,
        skills: expert.skills,
      }),
    ),
  preview: (id: string) => request<ContentPreview>(`${path(id)}/preview`),
  publish: (draft: ContentDetail, notes: string) =>
    request<ContentRelease>(
      `${path(draft.id)}/publish`,
      json("POST", { revision: draft.revision, notes }),
    ),
  pilot: (version: string, account_ids: string[], sequence: number) =>
    request<void>(
      `/content-admin/releases/${encodeURIComponent(version)}/pilot`,
      json("PUT", { account_ids, sequence }),
    ),
  transition: (version: string, action: "promote" | "withdraw" | "restore") =>
    request<void>(
      `/content-admin/releases/${encodeURIComponent(version)}/${action}`,
      { method: "POST" },
    ),
};
