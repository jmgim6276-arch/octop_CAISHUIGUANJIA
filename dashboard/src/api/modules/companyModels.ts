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
}
export interface KeyDraft {
  key_id: string;
  workspace: string;
  region: string;
  description: string;
  api_key: string;
}
export interface ModelOverview {
  keys: CompanyModelKey[];
  catalog: ModelCatalog | null;
  releases: { version: string; validated_at: number }[];
}
export interface AccountModelStatus {
  account_id: string;
  key_id: string | null;
  key_enabled: boolean;
  grant: {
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
export const companyModelsApi = {
  clientStatus: () => request<ClientModelStatus>("/company-models/client"),
  overview: () => request<ModelOverview>("/company-models"),
  addKey: (body: KeyDraft) =>
    request<void>("/company-models/keys", json("POST", body)),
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
    body: { token_allowance: number; enabled: boolean },
  ) => request<void>(accountPath(id), json("PATCH", body)),
};
