import { request, requestUpload } from "../request";

export type AdvisorStatus = {
  native: boolean;
  native_reason?:
    | "not_local"
    | "host_unavailable"
    | "runtime_unavailable"
    | null;
  calculator: boolean;
  analysis: boolean;
  version: string;
};
export type TaxField = {
  id: string;
  label: string;
  kind: "money" | "number" | "date" | "choice";
  hint: string;
  minimum: number;
  maximum: number;
  integer: boolean;
  hasDefault: boolean;
  defaultValue: number;
  options: string[];
  optionValues: number[];
};
export type TaxScenario = {
  id: string;
  category: string;
  title: string;
  description: string;
  basis: string;
  fields: TaxField[];
  recordColumns: TaxField[];
  recordLimit: number;
};
export type TaxCalculation = {
  scenarioId: string;
  values: Record<string, number>;
  unit: "元" | "万元";
  records?: Record<string, number>[];
  shareholders?: { type: number; share: number; generalPartner?: boolean }[];
  confirmed: true;
};
export type TaxResult = {
  title: string;
  summary: string;
  rows: {
    label: string;
    value: number;
    percent: boolean;
    explanation?: string;
  }[];
  notes: string[];
  conclusion: string;
  basis: string;
  reportText: string;
  detailText?: string;
};
export type AnalysisKind = "financial" | "invoice";
export type AnalysisOptions = Record<
  "industry" | "taxpayerType" | "enterpriseSize" | "region",
  { value: string; label: string }[]
>;
export type AnalysisResult = {
  title: string;
  period: string;
  company: string;
  reportText: string;
  summary: string;
};
export type AdvisorReport = Omit<AnalysisResult, "company"> & {
  id: string;
  customer_id: string;
  created_at: number;
  name: string;
  kind: AnalysisKind | "smart-tax";
  filename?: string;
  native_kind?: string;
  company?: string;
  credit_code?: string;
  pending_reason?: string;
};

export type HostAction = "account" | "updates" | "refresh" | "logout";
export type SurfaceCommand = {
  op: "mount" | "place" | "hide" | "heartbeat" | "close";
  lease: string;
  sequence: number;
  bounds?: number[];
  customer_id?: string;
};
export type ArchiveState = "saved" | "pending" | "retry" | "local";
export type CloudState =
  | "connecting"
  | "connected"
  | "unavailable"
  | "disabled"
  | "sso_not_bound"
  | "entitlement_inactive"
  | "device_limit_reached"
  | "busy";
const root = "/tax-desk/advisor";
const customer = (id?: string) =>
  id ? "?customer_id=" + encodeURIComponent(id) : "";
export const advisorApi = {
  status: (signal?: AbortSignal) =>
    request<AdvisorStatus>(root + "/status", { cache: "no-store", signal }),
  surface: (key: string, command: SurfaceCommand) =>
    request<{
      ok: true;
      report?: string;
      archive?: ArchiveState;
      cloud_error?: string;
      host_action?: HostAction;
    }>(root + "/embedded", {
      method: "POST",
      headers: { "X-KXCZ-Advisor-Host": key },
      body: JSON.stringify(command),
      keepalive: command.op === "close",
    }),
  cloud: (key: string, lease: string) =>
    request<{ state: CloudState; expires_at?: number }>(
      root + "/embedded/cloud",
      {
        method: "POST",
        headers: { "X-KXCZ-Advisor-Host": key },
        body: JSON.stringify({ lease }),
      },
    ),
  pending: () => request<AdvisorReport[]>(root + "/pending"),
  catalog: () => request<{ scenarios: TaxScenario[] }>(root + "/catalog"),
  options: () => request<AnalysisOptions>(root + "/options"),
  analyze: (data: FormData) =>
    requestUpload<AnalysisResult>(root + "/analyze", data),
  reports: (customerId: string) =>
    request<AdvisorReport[]>(root + "/reports" + customer(customerId)),
  calculate: (data: TaxCalculation, customerId?: string) =>
    request<TaxResult>(root + "/calculate" + customer(customerId), {
      method: "POST",
      body: JSON.stringify(data),
    }),
};
