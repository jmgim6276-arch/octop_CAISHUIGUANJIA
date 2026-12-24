import { request, requestUpload } from "../request";

export type AdvisorStatus = {
  native: boolean;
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
};

export type SurfaceCommand = {
  op: "mount" | "place" | "hide" | "heartbeat" | "close";
  lease: string;
  sequence: number;
  bounds?: number[];
};
const root = "/tax-desk/advisor";
const customer = (id?: string) =>
  id ? "?customer_id=" + encodeURIComponent(id) : "";
export const advisorApi = {
  status: () => request<AdvisorStatus>(root + "/status"),
  surface: (key: string, command: SurfaceCommand) =>
    request<{ ok: true }>(root + "/embedded", {
      method: "POST",
      headers: { "X-KXCZ-Advisor-Host": key },
      body: JSON.stringify(command),
      keepalive: command.op === "close",
    }),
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
