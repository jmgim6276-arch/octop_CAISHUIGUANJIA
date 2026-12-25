import { request } from "../request";

export interface CatalogModel {
  id: string;
  name: string;
  enabled: boolean;
  replacement: string | null;
  input: ("text" | "image")[];
}
export interface ModelCatalog {
  version: string;
  default_model: string;
  models: CatalogModel[];
}
export interface CompanyModelKey {
  key_id: string;
  workspace: string;
  region: string;
  description: string;
  enabled: number;
  account_id: string | null;
  customer_name: string | null;
  owner_username: string | null;
  matched_members?: { username: string; masked_phone: string | null }[];
  ownership_status: "unassigned" | "bound" | "unresolved";
  lifecycle:
    | "available"
    | "bound"
    | "pending_retirement"
    | "quarantined"
    | "retired";
}
export interface KeyRemarkSnapshot {
  account_id: string;
  binding_id: string;
  customer_name: string;
  owner_username: string;
}
export interface KeyRemarkStatus extends KeyRemarkSnapshot {
  suggested_remark: string;
  confirmed: boolean;
  confirmed_at: number | null;
  confirmed_by: string | null;
}
export interface KeyPage {
  keys: CompanyModelKey[];
  total: number;
  offset: number;
  limit: number;
}
export interface KeyBinding {
  reported_tokens?: number | null;
  binding_id: string;
  key_id: string;
  account_id: string;
  customer_name: string;
  owner_username: string | null;
  bound_at: number | null;
  usage_baseline: number | null;
  final_usage: number | null;
  closed_at: number | null;
  closed_by: string | null;
  closure_note: string | null;
}
export interface KeyDraft {
  key_id: string;
  workspace: string;
  region: string;
  description: string;
  api_key: string;
}
export interface KeyReuseCheck {
  check_id: string;
  validated_at: number;
  expires_at: number;
}
export interface KeyRetirement {
  final_usage: number;
  cutoff_at: number;
  upstream_stopped: boolean;
  requests_reconciled: boolean;
  note: string;
}
export interface KeyReuse {
  check_id: string;
  usage_baseline: number;
  measured_at: number;
  all_credentials_expired: boolean;
  note: string;
}
export interface ModelOverview {
  keys: CompanyModelKey[];
  catalog: ModelCatalog | null;
  releases: { version: string; validated_at: number }[];
}
export interface QuotaLimits {
  request_limit: number | null;
  request_limit_period: number | null;
  usage_limit: number | null;
  usage_limit_period: number | null;
  usage_limit_field: "total_tokens" | "input_tokens" | "output_tokens" | null;
  async_user_queue_limit: number | null;
  async_user_concurrency_limit: number | null;
}
export interface QuotaResult {
  status:
    | "ok"
    | "unconfigured"
    | "invalid_config"
    | "denied"
    | "throttled"
    | "empty"
    | "unavailable";
  snapshot: {
    model: string;
    workspace_id: string;
    model_limit: QuotaLimits | null;
    workspace_limit: QuotaLimits | null;
  } | null;
  checked_at: number | null;
}
export interface AccountModelStatus {
  reported_usage?: {
    issued: number;
    pending: number;
    overdue: number;
    untracked: number;
    tokens: number;
    synced_at: number | null;
    details: Array<{
      member_id: string;
      username: string;
      key_id: string;
      model: string;
      expert: string;
      calls: number;
      input_tokens: number;
      output_tokens: number;
      last_call: number;
    }>;
  };
  account_id: string;
  key_id: string | null;
  key_enabled: boolean;
  grant: {
    reconciliation_required?: number;
    reconciliation_ceiling?: number | null;
    phase: "trial" | "paid";
    token_allowance: number;
    expires_at: number;
    enabled: number;
  } | null;
}
const json = (method: string, body: unknown) => ({
  method,
  body: JSON.stringify(body),
});
const accountPath = (id: string) =>
  `/company-models/accounts/${encodeURIComponent(id)}`;
export interface ClientModelStatus {
  status: string;
  configuration: {
    catalog: ModelCatalog;
    usage_scope: "local_device";
    phase: "trial" | "paid";
    token_allowance: number;
    allowance_expires_at: number;
  } | null;
}
export interface CompanyModelTraffic {
  company_model_waiting: number;
  company_model_queued_total: number;
  company_model_queue_rejected_total: number;
  company_model_429_total: number;
  company_model_stream_throttles_total: number;
  company_model_retries_total: number;
  company_model_recovered_total: number;
  company_model_switches_total: number;
}

export const companyModelsApi = {
  traffic: () =>
    request<CompanyModelTraffic>("/admin/metrics", { cache: "no-store" }),
  clientStatus: () => request<ClientModelStatus>("/company-models/client"),
  overview: () => request<ModelOverview>("/company-models?include_keys=false"),
  quotas: (model: string) =>
    request<QuotaResult>(
      `/company-models/quotas?model=${encodeURIComponent(model)}`,
    ),
  keys: (search: string, lifecycle: string, offset: number) => {
    if (search.trim())
      return request<KeyPage>(
        "/company-models/keys/search",
        json("POST", {
          search,
          lifecycle: lifecycle || null,
          offset,
          limit: 25,
        }),
      );
    const params = new URLSearchParams({
      search,
      offset: String(offset),
      limit: "25",
    });
    if (lifecycle) params.set("lifecycle", lifecycle);
    return request<KeyPage>(`/company-models/keys?${params}`);
  },
  keyRemark: (id: string) =>
    request<KeyRemarkStatus>(
      `/company-models/keys/${encodeURIComponent(id)}/remark`,
    ),
  confirmKeyRemark: (id: string, snapshot: KeyRemarkSnapshot) =>
    request<void>(
      `/company-models/keys/${encodeURIComponent(id)}/remark`,
      json("POST", snapshot),
    ),
  history: (id: string) =>
    request<KeyBinding[]>(
      `/company-models/keys/${encodeURIComponent(id)}/history`,
    ),
  addKey: (body: KeyDraft) =>
    request<void>("/company-models/keys", json("POST", body)),
  pendingIssuance: (id: string) =>
    request<{ request_id: string; started_at: number }[]>(
      `/company-models/keys/${encodeURIComponent(id)}/pending-issuance`,
    ),
  reconcileIssuance: (
    id: string,
    body: {
      request_ids: string[];
      latest_possible_expiry: number;
      workers_stopped: boolean;
      upstream_stopped: boolean;
      note: string;
    },
  ) =>
    request<void>(
      `/company-models/keys/${encodeURIComponent(id)}/reconcile-issuance`,
      json("POST", body),
    ),
  retireKey: (id: string, body: KeyRetirement) =>
    request<void>(
      `/company-models/keys/${encodeURIComponent(id)}/retire`,
      json("POST", body),
    ),
  validateReuse: (id: string) =>
    request<KeyReuseCheck>(
      `/company-models/keys/${encodeURIComponent(id)}/validate-reuse`,
      { method: "POST" },
    ),
  reuseKey: (id: string, body: KeyReuse) =>
    request<void>(
      `/company-models/keys/${encodeURIComponent(id)}/reuse`,
      json("POST", body),
    ),
  setKeyEnabled: (id: string, enabled: boolean) =>
    request<void>(
      `/company-models/keys/${encodeURIComponent(id)}`,
      json("PATCH", { enabled }),
    ),
  publish: (body: ModelCatalog) =>
    request<void>("/company-models/catalog", json("POST", body)),
  restore: (version: string) =>
    request<void>(
      `/company-models/catalog/${encodeURIComponent(version)}/restore`,
      { method: "POST" },
    ),
  account: (id: string) => request<AccountModelStatus>(accountPath(id)),
  prepare: (id: string) =>
    request<AccountModelStatus>(accountPath(id), { method: "POST" }),
  updateGrant: (
    id: string,
    body: {
      token_allowance: number;
      enabled: boolean;
      reconciliation_note?: string;
    },
  ) => request<void>(accountPath(id), json("PATCH", body)),
};
