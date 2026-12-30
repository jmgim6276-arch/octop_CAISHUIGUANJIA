import type {
  Contract,
  ContractParagraph,
  Finding,
} from "../../api/modules/contracts";

export interface Passage {
  paragraph: number;
  start: number;
  end: number;
  quote: string;
}

export const tiers = ["strong", "balanced", "soft"] as const;
export type Tier = (typeof tiers)[number];

export function wording(finding: Finding, tier?: Tier) {
  const options = finding.suggestions;
  return (tier && options?.[tier]) || options?.balanced || finding.suggestion;
}

function paragraphOf(node: Node) {
  return (
    node instanceof Element ? node : node.parentElement
  )?.closest<HTMLElement>("[data-paragraph]");
}

// DOM offsets are UTF-16; the server records code points in the untouched paragraph.
// Ignore previous insertions when counting, but never let a user select an insertion.
export function selectedPassage(
  root: HTMLElement,
  paragraphs: ContractParagraph[],
  range: Range,
): Passage | null {
  const host = paragraphOf(range.startContainer);
  if (!host || !root.contains(host) || host !== paragraphOf(range.endContainer))
    return null;
  const paragraph = Number(host.dataset.paragraph);
  const original = paragraphs[paragraph]?.text;
  if (!original || range.collapsed) return null;
  for (const node of host.querySelectorAll("ins")) {
    if (range.intersectsNode(node)) return null;
  }
  const before = range.cloneRange();
  before.selectNodeContents(host);
  before.setEnd(range.startContainer, range.startOffset);
  const fragment = before.cloneContents();
  fragment.querySelectorAll("ins").forEach((ins) => ins.remove());
  const start = Array.from(fragment.textContent ?? "").length;
  const quote = range.toString();
  const end = start + Array.from(quote).length;
  if (
    !quote.trim() ||
    Array.from(original).slice(start, end).join("") !== quote
  )
    return null;
  return { paragraph, start, end, quote };
}

export function placeholders(paragraphs: ContractParagraph[]) {
  const items = new Map<string, { paragraph: number; count: number }>();
  paragraphs.forEach(({ text }, paragraph) => {
    for (const match of text.matchAll(
      /【([^【】\n]{1,60})】|\{\{([^{}\n]{1,60})\}\}|\[\[([^\u005b\u005d\n]{1,60})\]\]|[_＿]{2,}/g,
    )) {
      const label = (match[1] ?? match[2] ?? match[3] ?? match[0]).trim();
      if (!label || label === "以下无正文") continue;
      const current = items.get(label);
      if (current) current.count++;
      else items.set(label, { paragraph, count: 1 });
    }
  });
  return Array.from(items, ([label, info]) => ({ label, ...info }));
}

export function matches(f: Finding, query: string) {
  return [
    f.title,
    f.reason,
    f.quote,
    f.suggestion,
    f.replacement,
    ...Object.values(f.suggestions ?? {}),
  ].some((text) => text.toLowerCase().includes(query.toLowerCase()));
}

export type Query =
  | { kind: "keyword"; text: string }
  | { kind: "rvChanges" }
  | { kind: "rvTop" }
  | { kind: "rvPlaceholders" };
export interface Result {
  paragraph: number;
  title: string;
  id?: string;
  detail?: string;
  excluded?: boolean;
}

export function localResults(doc: Contract, query: Query): Result[] {
  const findingRow = (f: Finding): Result => ({
    paragraph: f.paragraph,
    title: f.title,
    id: f.id,
    excluded: f.status === "accepted" && !!f.issue,
    detail: f.status === "accepted" ? f.replacement : f.reason,
  });
  if (query.kind === "rvPlaceholders")
    return placeholders(doc.paragraphs).map(({ label, count, paragraph }) => ({
      title: "【" + label + "】" + (count > 1 ? " × " + count : ""),
      paragraph,
    }));
  if (query.kind === "rvChanges")
    return doc.findings.filter((f) => f.status === "accepted").map(findingRow);
  if (query.kind === "rvTop")
    return doc.findings
      .filter((f) => f.status === "pending")
      .sort(
        (a, b) => a.level.localeCompare(b.level) || a.paragraph - b.paragraph,
      )
      .slice(0, 3)
      .map(findingRow);
  const needle = query.text.toLowerCase();
  const rows = doc.findings.filter((f) => matches(f, needle)).map(findingRow);
  const found = new Set(rows.map((row) => row.paragraph));
  for (const [paragraph, { text }] of doc.paragraphs.entries()) {
    if (rows.length > 20) break;
    const pos = text.toLowerCase().indexOf(needle);
    if (pos < 0 || found.has(paragraph)) continue;
    const start = Math.max(0, pos - 30);
    rows.push({
      paragraph,
      title: (start ? "…" : "") + text.slice(start, pos + needle.length + 60),
    });
  }
  return rows;
}
