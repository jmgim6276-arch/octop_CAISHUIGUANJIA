import { request, requestBlob } from "../request";

export interface Customer {
  id: string;
  name: string;
  kind: string;
  aliases: string[];
  tax_id: string;
  industry: string;
  contact: string;
  tags: string[];
  notes: string;
  summary: string;
  summary_sources: string[];
  summary_updated_at?: number;
  material_count: number;
  pending_count: number;
  last_contact: number;
}
export interface ArchiveItem {
  id: string;
  kind: string;
  filename: string;
  text: string;
  status: string;
  blob?: string;
  thread_id?: string;
  agent_id?: string;
  source_available?: boolean;
  source_status?: string;
  role?: string;
  coverage?: string;
  size?: number;
  created_at: number;
  shared?: boolean;
  error?: string;
  associations: {
    id: string;
    customer_id: string;
    customer_name: string;
    excerpt: string;
  }[];
}
export interface Followup {
  id: string;
  customer_id: string;
  title: string;
  due_date: string;
  status: string;
  sources: string[];
}
export interface ArchiveJob {
  id: string;
  state: string;
  kind: string;
  error?: string;
  thread_ids?: string[];
  done?: string[];
  failures?: { thread_id: string; error: string }[];
}
export interface TrashRow {
  id: string;
  name?: string;
  filename?: string;
  title?: string;
  resource: string;
  deleted_at: number;
}
export interface HistoryCandidate {
  thread_id: string;
  agent_id: string;
  agent_name: string;
  title: string;
  created_at: number;
  last_active: number;
  attachment_count: number | null;
}
export interface ArchiveSettings {
  model_ref: string;
  paused: boolean;
}

const body = (method: string, data?: unknown): RequestInit => ({
  method,
  ...(data === undefined ? {} : { body: JSON.stringify(data) }),
});
export const customersApi = {
  list: () => request<Customer[]>("/customers"),
  save: (data: Partial<Customer>, id?: string) =>
    request<Customer>(
      id ? `/customers/${id}` : "/customers",
      body(id ? "PATCH" : "POST", data),
    ),
  remove: (id: string) => request(`/customers/${id}`, body("DELETE")),
  merge: (id: string, target_id: string) =>
    request(`/customers/${id}/merge`, body("POST", { target_id })),
  items: (id: string) => request<ArchiveItem[]>(`/customers/${id}/items`),
  inbox: () => request<ArchiveItem[]>("/customer-archive/inbox"),
  original: (id: string) =>
    request<ArchiveItem>(`/customer-archive/items/${id}`),
  file: (id: string) => requestBlob(`/customer-archive/items/${id}/content`),
  assign: (
    id: string,
    associations: { customer_id: string; excerpt: string }[],
  ) =>
    request(
      `/customer-archive/items/${id}/associations`,
      body("PATCH", { associations }),
    ),
  exclude: (id: string) =>
    request(`/customer-archive/items/${id}/exclude`, body("POST")),
  trash: () => request<TrashRow[]>("/customer-archive/trash"),
  recycle: (kind: string, id: string) =>
    request(`/customer-archive/${kind}/${id}`, body("DELETE")),
  restore: (kind: string, id: string) =>
    request(`/customer-archive/${kind}/${id}/restore`, body("POST")),
  followups: () => request<Followup[]>("/customer-archive/followups"),
  addFollowup: (cid: string, data: Partial<Followup>) =>
    request(`/customers/${cid}/followups`, body("POST", data)),
  editFollowup: (id: string, data: Partial<Followup>) =>
    request(`/customer-archive/followups/${id}`, body("PATCH", data)),
  settings: (initialModelRef = "") =>
    request<ArchiveSettings>(
      `/customer-archive/settings?initial_model_ref=${encodeURIComponent(
        initialModelRef,
      )}`,
    ),
  setSettings: (data: ArchiveSettings) =>
    request<ArchiveSettings>("/customer-archive/settings", body("PUT", data)),
  jobs: () => request<ArchiveJob[]>("/customer-archive/jobs"),
  jobAction: (id: string, action: string) =>
    request(`/customer-archive/jobs/${id}`, body("POST", { action })),
  history: () =>
    request<HistoryCandidate[]>("/customer-archive/history-preview"),
  importHistory: (thread_ids: string[]) =>
    request("/customer-archive/history-imports", body("POST", { thread_ids })),
};
