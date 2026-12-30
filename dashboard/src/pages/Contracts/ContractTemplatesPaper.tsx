import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { ContractParagraph } from "../../api/modules/contracts";
import shared from "./index.module.less";
import s from "./ContractTemplates.module.less";

export interface Occurrence {
  paragraph: number;
  start: number;
  end: number;
  quote: string;
}
export interface Variable {
  name: string;
  kind: "text" | "number" | "date" | "amount";
  required: boolean;
  pending: boolean;
  occurrences: Occurrence[];
}
type Mark = Occurrence & { index: number };
type Cell = { span: number; items: number[] };
type Row = Map<number, Cell>;
type Grid = Map<number, Row>;

// Retain paragraph identities inside table cells, including merged cells.
function group(paragraphs: ContractParagraph[]) {
  const blocks: (Grid | number)[] = [];
  let last: number | undefined;
  let grid: Grid = new Map();
  paragraphs.forEach(({ grid: g }, i) => {
    if (!g) {
      blocks.push(i);
      last = undefined;
      return;
    }
    if (g.table !== last) {
      grid = new Map();
      blocks.push(grid);
      last = g.table;
    }
    const row: Row = grid.get(g.row) ?? new Map();
    const cell = row.get(g.col) ?? { span: g.span, items: [] };
    cell.items.push(i);
    row.set(g.col, cell);
    grid.set(g.row, row);
  });
  return blocks;
}

interface Props {
  paragraphs: ContractParagraph[];
  variables: Variable[];
  active: number;
  onSelect: (index: number) => void;
  onMark: (loc: Occurrence) => void;
}

export default function TemplatePaper({
  paragraphs,
  variables,
  active,
  onSelect,
  onMark,
}: Props) {
  const { t } = useTranslation(undefined, { keyPrefix: "contracts" });
  const pane = useRef<HTMLDivElement>(null);
  const [bubble, setBubble] = useState<{
    loc: Occurrence;
    left: number;
    top: number;
    error?: string;
  }>();
  const blocks = useMemo(() => group(paragraphs), [paragraphs]);
  const marks = useMemo(() => {
    const result = new Map<number, Mark[]>();
    variables.forEach(({ occurrences }, index) =>
      occurrences.forEach((o) => {
        const row = result.get(o.paragraph) ?? [];
        row.push({ ...o, index });
        result.set(o.paragraph, row);
      }),
    );
    for (const list of result.values()) list.sort((a, b) => a.start - b.start);
    return result;
  }, [variables]);
  useEffect(() => {
    const dismiss = () => setBubble(undefined);
    window.addEventListener("resize", dismiss);
    return () => window.removeEventListener("resize", dismiss);
  }, []);
  useEffect(() => {
    setBubble(undefined);
  }, [variables]);

  function readSelection() {
    setBubble(undefined);
    const sel = window.getSelection(),
      host = pane.current;
    if (!sel?.rangeCount || sel.isCollapsed || !host) return;
    const range = sel.getRangeAt(0);
    const node = range.startContainer;
    const p = (
      node instanceof Element ? node : node.parentElement
    )?.closest<HTMLElement>("[data-para]");
    if (!p || !host.contains(p)) return;
    const paragraph = Number(p.dataset.para);
    const pre = range.cloneRange();
    pre.selectNodeContents(p);
    pre.setEnd(range.startContainer, range.startOffset);
    // Python indexes code points, DOM Range indexes UTF-16. Measure the prefix, never search the quote.
    const start = Array.from(pre.toString()).length;
    const quote = range.toString();
    if (!quote.trim()) return;
    const end = start + Array.from(quote).length;
    const invalid =
      !p.contains(range.endContainer) ||
      end - start > 500 ||
      Array.from(paragraphs[paragraph].text).slice(start, end).join("") !==
        quote;
    const overlap = marks
      .get(paragraph)
      ?.some((o) => o.start < end && o.end > start);
    const rect = range.getBoundingClientRect?.() ?? p.getBoundingClientRect();
    const bounds = host.getBoundingClientRect();
    const left = Math.max(
      bounds.left + 6,
      Math.min(bounds.right - 175, rect.left + rect.width / 2 - 60),
    );
    const top = rect.top > bounds.top + 48 ? rect.top - 42 : rect.bottom + 6;
    setBubble({
      loc: { paragraph, start, end, quote },
      left,
      top,
      error: invalid ? "tplBadSelection" : overlap ? "tplOverlap" : undefined,
    });
  }
  function paragraph(i: number) {
    const { text, grid } = paragraphs[i];
    const title = !grid && i === 0 && text.length < 70;
    const parts: ReactNode[] = [];
    const entries = marks.get(i);
    const chars = entries ? Array.from(text) : [];
    let pos = 0;
    for (const m of entries ?? []) {
      parts.push(chars.slice(pos, m.start).join(""));
      parts.push(
        <mark
          key={m.start}
          data-field={m.index}
          data-active={active === m.index}
          title={variables[m.index].name}
          onClick={() => {
            if (!window.getSelection()?.toString()) onSelect(m.index);
          }}
        >
          {m.quote}
        </mark>,
      );
      pos = m.end;
    }
    parts.push(entries ? chars.slice(pos).join("") : text);
    return (
      <p key={i} className={title ? shared.docTitle : undefined} data-para={i}>
        {text ? parts : "\u00a0"}
      </p>
    );
  }
  return (
    <div
      ref={pane}
      className={shared.canvas}
      onScroll={() => setBubble(undefined)}
    >
      <article
        aria-label={t("paper")}
        className={shared.paper}
        onMouseUp={readSelection}
        onKeyUp={readSelection}
        onTouchEnd={() => window.setTimeout(readSelection, 0)}
      >
        {blocks.map((g, i) =>
          typeof g === "number" ? (
            paragraph(g)
          ) : (
            <div className={shared.table} key={"t" + i}>
              <table>
                <tbody>
                  {Array.from(g, ([r, row]) => (
                    <tr key={r}>
                      {Array.from(row, ([c, cell]) => (
                        <td key={c} colSpan={cell.span}>
                          {cell.items.map(paragraph)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ),
        )}
      </article>
      {bubble && (
        <div
          className={s.bubble}
          style={{ left: bubble.left, top: bubble.top }}
          onMouseDown={(e) => e.preventDefault()}
        >
          {bubble.error ? (
            <span role="alert">{t(bubble.error)}</span>
          ) : (
            <button
              type="button"
              onClick={() => {
                onMark(bubble.loc);
                setBubble(undefined);
                window.getSelection()?.removeAllRanges();
              }}
            >
              {t("tplMark")}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
