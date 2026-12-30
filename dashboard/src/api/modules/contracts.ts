import { request, requestBlob, requestUpload } from "../request";

export type Mode = "all" | "general" | "tax";
export type Stance = "甲方" | "乙方" | "中立";
export type Level = "A" | "B" | "C";
export interface ContractOptions {
  customer_id: string;
  mode: Mode;
  stance: Stance;
}
export interface ContractRecord extends ContractOptions {
  id: string;
  filename: string;
  customer_name: string;
  created_at: string;
  updated_at: string;
  revision: number;
  manual: number;
  tax_rules: boolean;
  scanned?: boolean;
  top_level?: Level | null;
  scan_ms?: number;
  count: number;
  accepted: number;
  ignored: number;
}
export interface ContractParagraph {
  path: string;
  text: string;
  grid?: { table: number; row: number; col: number; span: number } | null;
}
export interface Decision {
  id: string;
  status: "pending" | "accepted" | "ignored";
  replacement: string;
}
export interface Finding extends Decision {
  source: "general" | "tax" | "manual";
  suggestions?: Partial<Record<"strong" | "balanced" | "soft", string>>;
  level: Level;
  title: string;
  reason: string;
  quote: string;
  suggestion: string;
  paragraph: number;
  start: number;
  end: number;
  issue: string | null;
}
export interface Contract extends ContractRecord {
  version: string;
  paragraphs: ContractParagraph[];
  findings: Finding[];
}

export interface ContractTurn {
  template_id?: string;
  text: string;
  reply: "confirm" | "needFile" | "guide" | "otherTask";
  file?: string;
}
export interface ContractDialog extends ContractOptions {
  id: string;
  title: string;
  updated_at: string;
  record_id: string;
  turns: ContractTurn[];
}
const dialogUrl = (id: string) =>
  "/contracts/dialogs/" + encodeURIComponent(id);
const url = (id: string) => "/contracts/" + encodeURIComponent(id);
export const contractsApi = {
  dialogs: () => request<ContractDialog[]>("/contracts/dialogs"),
  createDialog: (turn: ContractTurn & ContractOptions) =>
    request<ContractDialog>("/contracts/dialogs", {
      method: "POST",
      body: JSON.stringify(turn),
    }),
  appendTurn: (id: string, turn: ContractTurn & ContractOptions) =>
    request<ContractDialog>(dialogUrl(id) + "/turns", {
      method: "POST",
      body: JSON.stringify(turn),
    }),
  linkRecord: (id: string, record_id: string) =>
    request<ContractDialog>(dialogUrl(id) + "/record", {
      method: "PUT",
      body: JSON.stringify({ record_id }),
    }),
  removeDialog: (id: string) => request(dialogUrl(id), { method: "DELETE" }),
  list: () => request<ContractRecord[]>("/contracts"),
  get: (id: string) => request<Contract>(url(id)),
  create: (values: ContractOptions, file?: File, stageOnly = false) => {
    const body = new FormData();
    if (stageOnly) body.set("stage_only", "true");
    body.set("mode", values.mode);
    body.set("stance", values.stance);
    if (values.customer_id) body.set("customer_id", values.customer_id);
    if (file) body.set("file", file);
    return requestUpload<Contract>(
      file ? "/contracts" : "/contracts/sample",
      body,
    );
  },
  remove: (id: string) => request(url(id), { method: "DELETE" }),
  decide: ({ id, version }: Contract, changes: Decision[]) =>
    request<Contract>(url(id) + "/decisions", {
      method: "PUT",
      body: JSON.stringify({ version, changes }),
    }),
  original: (id: string) => requestBlob(url(id) + "/original"),
  scan: ({ id, version }: Contract, { mode, stance }: ContractOptions) =>
    request<Contract>(url(id) + "/scan", {
      method: "POST",
      body: JSON.stringify({ version, mode, stance }),
    }),
  manual: (
    { id, version }: Contract,
    edit: Pick<
      Finding,
      "paragraph" | "start" | "end" | "quote" | "replacement"
    >,
  ) =>
    request<Contract>(url(id) + "/manual", {
      method: "POST",
      body: JSON.stringify({ version, ...edit }),
    }),
  report: ({ id, version }: Contract, audience: "report" | "counterparty") =>
    requestBlob(
      url(id) + "/" + audience + "?version=" + encodeURIComponent(version),
    ),
  revised: ({ id, version }: Contract) =>
    requestBlob(url(id) + "/revised?version=" + encodeURIComponent(version)),
};
