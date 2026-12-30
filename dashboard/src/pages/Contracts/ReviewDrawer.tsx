import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  ChevronDown,
  ChevronUp,
  Search,
  X,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import type { Contract } from "../../api/modules/contracts";
import {
  localResults,
  type Passage,
  type Query,
  type Result,
} from "./ReviewTools";
import r from "./Review.module.less";

interface Props {
  doc: Contract;
  context?: Passage | null;
  setContext: (value?: Passage | null) => void;
  jump: (row: Result) => void;
}

const chips = ["rvTop", "rvChanges", "rvPlaceholders"] as const;

export default function ReviewDrawer({
  doc,
  context,
  setContext,
  jump,
}: Props) {
  const { t } = useTranslation(undefined, { keyPrefix: "contracts" });
  const [input, setInput] = useState("");
  const [history, setHistory] = useState<Query[]>([]);
  const [above, setAbove] = useState(false);
  const field = useRef<HTMLInputElement>(null);
  const expand = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const open = context !== undefined;
  // Render contextual hits immediately, and avoid rescanning the document on every keystroke.
  const entries = useMemo(() => {
    if (!open) return [];
    const queries: Query[] = context
      ? [...history, { kind: "keyword", text: context.quote }]
      : history;
    return queries.map((query) => ({
      query,
      results: localResults(doc, query),
    }));
  }, [open, context, history, doc]);
  function close() {
    setContext(undefined);
    expand.current?.focus();
  }
  useEffect(() => {
    if (!open) return;
    field.current?.focus();
    const escape = (event: KeyboardEvent) => {
      if (
        event.key === "Escape" &&
        !event.isComposing &&
        !document.querySelector(".ant-modal-wrap:not([style*='display: none'])")
      ) {
        setContext(undefined);
        expand.current?.focus();
      }
    };
    document.addEventListener("keydown", escape);
    return () => document.removeEventListener("keydown", escape);
  }, [open, setContext, context]);
  useEffect(() => {
    const view = list.current;
    if (view) view.scrollTop = view.scrollHeight;
    setAbove(false);
  }, [history, open, context]);

  function ask(query: Query) {
    setHistory((rows) => [...rows.slice(-9), query]);
    setInput("");
    setContext(null);
    field.current?.focus();
  }
  const text = input.trim() || context?.quote.trim();
  return (
    <div className={r.dock}>
      {open && (
        <div className={r.panel} role="dialog" aria-label={t("rvDrawerTitle")}>
          <header>
            <strong>{t("rvDrawerTitle")}</strong>
            <button
              type="button"
              onClick={() => {
                setHistory([]);
                setContext(null);
                setInput("");
              }}
              disabled={!history.length && !context && !input}
            >
              {t("rvClear")}
            </button>
            <button
              type="button"
              aria-label={t("rvDrawerClose")}
              title="Esc"
              onClick={close}
            >
              <X size={16} />
            </button>
          </header>
          <div
            className={r.history}
            ref={list}
            onScroll={(e) => {
              const el = e.currentTarget;
              setAbove(el.scrollHeight - el.scrollTop - el.clientHeight > 50);
            }}
          >
            <small>{t("rvDrawerNote")}</small>
            {entries.map(({ query, results }, index) => {
              return (
                <section key={index}>
                  <p>{query.kind === "keyword" ? query.text : t(query.kind)}</p>
                  {!results.length && <small>{t("rvEmpty")}</small>}
                  {results.slice(0, 20).map((row, i) => (
                    <button
                      key={i}
                      type="button"
                      title={t("rvLocateText", { n: row.paragraph + 1 })}
                      onClick={() => {
                        close();
                        jump(row);
                      }}
                    >
                      <span>
                        {row.id
                          ? t("rvZoom")
                          : t("rvParagraph", { n: row.paragraph + 1 })}
                      </span>
                      <b>{row.title}</b>
                      {row.excluded && <span> · {t("rvUnwritten")}</span>}
                      {row.detail && <small>{row.detail}</small>}
                    </button>
                  ))}
                  {results.length > 20 && <small>{t("rvMaxResults")}</small>}
                </section>
              );
            })}
          </div>
          {above && (
            <button
              type="button"
              className={r.toBottom}
              aria-label={t("rvBottom")}
              onClick={() => {
                if (list.current)
                  list.current.scrollTop = list.current.scrollHeight;
              }}
            >
              <ArrowDown size={16} />
            </button>
          )}
          <div className={r.chips}>
            {chips.map((kind) => (
              <button type="button" key={kind} onClick={() => ask({ kind })}>
                {t(kind)}
              </button>
            ))}
          </div>
        </div>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (text) ask({ kind: "keyword", text });
        }}
      >
        <button
          type="button"
          aria-expanded={open}
          ref={expand}
          title={t(open ? "rvDrawerClose" : "rvDrawerOpen")}
          onClick={() => (open ? close() : setContext(null))}
        >
          {open ? <ChevronDown size={15} /> : <ChevronUp size={15} />}
          {t("rvLocal")}
        </button>
        {context && (
          <button
            type="button"
            className={r.context}
            title={context.quote}
            aria-label={t("rvRemoveContext")}
            onClick={() => setContext(null)}
          >
            <span>{context.quote}</span>
            <X size={13} />
          </button>
        )}
        <input
          ref={field}
          maxLength={4000}
          aria-label={t("rvDrawerHint")}
          placeholder={t("rvDrawerHint")}
          value={input}
          onFocus={() => {
            if (!open) setContext(null);
          }}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (
              e.key === "Backspace" &&
              !input &&
              context &&
              !e.nativeEvent.isComposing
            )
              setContext(null);
          }}
        />
        <button type="submit" disabled={!text} aria-label={t("rvLookup")}>
          {text ? <ArrowUp size={16} /> : <Search size={16} />}
        </button>
      </form>
    </div>
  );
}
