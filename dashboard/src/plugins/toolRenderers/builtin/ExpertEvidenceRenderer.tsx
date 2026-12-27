import { useState } from "react";
import { BookOpen, ChevronRight, ExternalLink } from "lucide-react";
import { useTranslation } from "react-i18next";
import type { ToolRenderProps } from "../types";
import chat from "../../../pages/Chat/index.module.less";
import styles from "./ExpertEvidenceRenderer.module.less";

type Fields = Record<string, unknown>;

function fields(value: unknown): Fields {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Fields)
    : {};
}

function text(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

function knowledgeLink(value: string): string | undefined {
  if (
    !value.startsWith("https://www.opencpai.com/knowledge/") ||
    /[\s\\]/.test(value)
  )
    return;
  try {
    const url = new URL(value);
    if (
      url.origin === "https://www.opencpai.com" &&
      !url.username &&
      !url.password &&
      url.pathname.startsWith("/knowledge/") &&
      !/%(?:25|2e|2f|5c)/i.test(url.pathname)
    )
      return url.href;
  } catch {
    // Invalid or untrusted links are omitted. The text remains available.
  }
}

function DocumentInfo({ item }: { item: Fields }) {
  const { t } = useTranslation();
  const href = knowledgeLink(text(item.url));
  return (
    <div className={styles.document}>
      {text(item.title) && <strong>{text(item.title)}</strong>}
      <div className={styles.meta}>
        {text(item.document_number) && (
          <span>{text(item.document_number)}</span>
        )}
        {text(item.agency) && <span>{text(item.agency)}</span>}
        {text(item.publication_date) && (
          <span>
            {t("expertEvidence.published")} {text(item.publication_date)}
          </span>
        )}
        <span>{text(item.effective) || t("expertEvidence.missing")}</span>
        {text(item.valid_from) && (
          <span>
            {t("expertEvidence.from")} {text(item.valid_from)}
          </span>
        )}
        {text(item.valid_until) && (
          <span>
            {t("expertEvidence.until")} {text(item.valid_until)}
          </span>
        )}
        {href && (
          <a href={href} target="_blank" rel="noopener noreferrer">
            {t("expertEvidence.open")} <ExternalLink size={12} aria-hidden />
          </a>
        )}
      </div>
      {text(item.summary) && (
        <div>
          <div className={chat.inlineToolSectionLabel}>
            {t("expertEvidence.summary")}
          </div>
          {text(item.summary)}
        </div>
      )}
    </div>
  );
}

/** Plain text only. Never pass an external excerpt to HTML, Markdown or media renderers. */
export function ExpertEvidenceRenderer({ data, status }: ToolRenderProps) {
  const { t } = useTranslation();
  const [expanded, setExpanded] = useState(false);
  const item = fields(data);
  const action = text(item.action);
  const source = text(item.source);
  const error = text(item.error);
  const results = Array.isArray(item.results) ? item.results.map(fields) : null;
  const providers = Array.isArray(item.providers)
    ? item.providers.map(text).filter(Boolean)
    : [];
  const failed = !!error || status === "error";
  const running = status === "running" && !failed;
  const title =
    failed || !["search", "read", "review", "sources"].includes(action)
      ? t("expertEvidence.fallback")
      : t("expertEvidence." + action);
  let detail = source;
  let badge = "";
  let body = <div>{t("expertEvidence.unavailable")}</div>;

  if (failed) {
    badge = t("expertEvidence.error");
    detail = "";
    body = <div>{error || t("expertEvidence.unavailable")}</div>;
  } else if (running) {
    badge = t("common.running");
  } else if (action === "sources") {
    const names = providers.map((kind) =>
      kind === "qxy-open"
        ? t("expertEvidence.qxy")
        : kind === "opencpai"
        ? t("expertEvidence.opencpai")
        : kind,
    );
    body = (
      <>
        <div>{names.join(" · ") || t("expertEvidence.noProvider")}</div>
        {text(item.note) && (
          <div className={styles.meta}>{text(item.note)}</div>
        )}
      </>
    );
  } else if (action === "search" && results) {
    badge = t("expertEvidence.count", { total: results.length });
    body = results.length ? (
      <div className={styles.scroll} tabIndex={0} aria-label={title}>
        {results.map((result, index) => (
          <DocumentInfo item={result} key={index} />
        ))}
      </div>
    ) : (
      <div>{t("expertEvidence.none")}</div>
    );
  } else if (action === "read" || action === "search") {
    if (action === "read") {
      detail = text(item.document_number) || text(item.title) || source;
      badge = text(item.effective);
    }
    body = (
      <>
        {(action === "read" ||
          text(item.title) ||
          knowledgeLink(text(item.url))) && <DocumentInfo item={item} />}
        <div className={chat.inlineToolSection}>
          {(item.truncated === "true" || item.truncated === true) && (
            <strong>{t("expertEvidence.partial")}</strong>
          )}
          {action === "read" && (
            <div className={chat.inlineToolSectionLabel}>
              {t("expertEvidence.body")}
            </div>
          )}
          <div className={styles.scroll} tabIndex={0} aria-label={title}>
            {text(item.content) || t("expertEvidence.unavailable")}
          </div>
        </div>
      </>
    );
  } else if (action === "review") {
    detail = [text(item.reference), text(item.article)]
      .filter(Boolean)
      .join(" · ");
    badge = text(item.status);
    body = (
      <>
        {text(item.title) && <strong>{text(item.title)}</strong>}
        <div>{detail}</div>
        <div className={styles.meta}>
          {text(item.as_of) && (
            <span>
              {t("expertEvidence.asOf")} {text(item.as_of)}
            </span>
          )}
          {text(item.text_status) && (
            <span>
              {t("expertEvidence.textCheck")} · {text(item.text_status)}
            </span>
          )}
        </div>
        {text(item.quote) && (
          <div>
            <div className={chat.inlineToolSectionLabel}>
              {t("expertEvidence.quote")}
            </div>
            <blockquote className={styles.quote}>{text(item.quote)}</blockquote>
          </div>
        )}
        <div>
          <div className={chat.inlineToolSectionLabel}>
            {t("expertEvidence.reason")}
          </div>
          {text(item.reason) || t("expertEvidence.unavailable")}
        </div>
      </>
    );
  }
  return (
    <div>
      <button
        type="button"
        className={chat.inlineToolSummary}
        aria-expanded={expanded}
        aria-busy={running || undefined}
        disabled={running}
        onClick={() => setExpanded((open) => !open)}
      >
        <span className={chat.inlineToolIcon}>
          <BookOpen size={14} aria-hidden />
        </span>
        <span className={chat.inlineToolName}>
          {[title, detail].filter(Boolean).join(" · ")}
        </span>
        <span className={chat.inlineToolStatus}>{badge}</span>
        <ChevronRight
          size={14}
          className={[
            chat.inlineToolChevron,
            expanded ? chat.inlineToolChevronOpen : "",
          ].join(" ")}
          aria-hidden
        />
      </button>
      {expanded && !running && (
        <div className={[chat.inlineToolDetails, styles.details].join(" ")}>
          {!failed && (action === "read" || action === "review") && (
            <div className={styles.meta}>
              {source || t("expertEvidence.unknown")}
            </div>
          )}
          {body}
        </div>
      )}
    </div>
  );
}
