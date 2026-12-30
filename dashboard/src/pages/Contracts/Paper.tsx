import { memo, useMemo } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type {
  Contract,
  ContractParagraph,
  Finding,
} from "../../api/modules/contracts";
import s from "./index.module.less";
import r from "./Review.module.less";

interface Props {
  doc: Contract;
  active: string;
  preview: boolean;
  onPick: (id: string) => void;
}

// Grid coordinates refer to physical cells. Keep the original paragraph numbers
// even if a single cell contains several paragraphs.
function layout(paragraphs: ContractParagraph[]) {
  const groups: (
    | number
    | Map<number, Map<number, { span: number; items: number[] }>>
  )[] = [];
  let table: number | undefined;
  let rows = new Map<number, Map<number, { span: number; items: number[] }>>();
  paragraphs.forEach(({ grid }, i) => {
    if (!grid) {
      table = undefined;
      groups.push(i);
      return;
    }
    if (table !== grid.table) {
      table = grid.table;
      rows = new Map();
      groups.push(rows);
    }
    const row =
      rows.get(grid.row) ??
      new Map<number, { span: number; items: number[] }>();
    const cell = row.get(grid.col) ?? { span: grid.span, items: [] };
    cell.items.push(i);
    row.set(grid.col, cell);
    rows.set(grid.row, row);
  });
  return groups;
}

function Paper({ doc, active, preview, onPick }: Props) {
  const { t } = useTranslation(undefined, { keyPrefix: "contracts" });
  const groups = useMemo(() => layout(doc.paragraphs), [doc.paragraphs]);
  const matches = useMemo(() => {
    const map = new Map<number, Finding[]>();
    for (const f of doc.findings) {
      const list = map.get(f.paragraph) ?? [];
      list.push(f);
      map.set(f.paragraph, list);
    }
    for (const list of map.values()) list.sort((a, b) => a.start - b.start);
    return map;
  }, [doc.findings]);
  function paragraph(i: number) {
    const { text, grid } = doc.paragraphs[i];
    const findings = matches.get(i);
    const title = !grid && i === 0 && text.length < 70;
    const heading =
      !grid &&
      text.length < 50 &&
      /^(第[一二三四五六七八九十百\d]+[条章节]|[一二三四五六七八九十]+[、.])/.test(
        text,
      );
    const cls = title ? s.docTitle : heading ? s.heading : undefined;
    if (!findings?.length)
      return (
        <p className={cls} key={i} data-paragraph={i}>
          {text || "\u00a0"}
        </p>
      );
    // Server offsets count Unicode code points. JS slice on a string would count UTF-16 units.
    const chars = Array.from(text);
    const content: ReactNode[] = [];
    let pos = 0;
    for (const f of findings) {
      if (f.start < pos || chars.slice(f.start, f.end).join("") !== f.quote)
        continue;
      content.push(chars.slice(pos, f.start).join(""));
      const changed = preview && f.status === "accepted" && !f.issue;
      content.push(
        <span
          role="button"
          tabIndex={0}
          key={f.id}
          data-mark={f.id}
          data-level={f.level}
          data-status={f.status}
          className={s.mark}
          aria-pressed={f.id === active}
          onClick={() => {
            if (document.getSelection()?.isCollapsed !== false) onPick(f.id);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              onPick(f.id);
            }
          }}
          title={f.title}
        >
          {changed ? (
            <>
              <del>{f.quote}</del>
              <ins>{f.replacement}</ins>
            </>
          ) : (
            f.quote
          )}
        </span>,
      );
      pos = f.end;
    }
    content.push(chars.slice(pos).join(""));
    return (
      <p className={cls} key={i} data-paragraph={i}>
        {content}
      </p>
    );
  }
  return (
    <article className={s.paper + " " + r.selectable} aria-label={t("paper")}>
      {groups.map((g, i) =>
        typeof g === "number" ? (
          paragraph(g)
        ) : (
          <div key={"table" + i} className={s.table} data-grid>
            <table>
              <tbody>
                {Array.from(g.entries(), ([r, cells]) => (
                  <tr key={r}>
                    {Array.from(cells.entries(), ([c, { span, items }]) => (
                      <td key={c} colSpan={span}>
                        {items.map(paragraph)}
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
  );
}
export default memo(Paper);
