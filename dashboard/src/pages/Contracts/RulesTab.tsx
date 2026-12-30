import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Drawer,
  Input,
  Modal,
  Popconfirm,
  Select,
  Spin,
  Switch,
} from "antd";
import { ChevronDown, Copy, Download, Plus, Search } from "lucide-react";
import { useTranslation } from "react-i18next";
import { request } from "../../api/request";
import type { Level } from "../../api/modules/contracts";
import { parseApiError } from "../../utils/apiError";
import { copyText } from "../../utils/copyText";
import { isInAppBrowser } from "../../utils/inAppBrowser";
import { saveBlobAsFile } from "../../utils/saveBlobAsFile";
import s from "./RulesTab.module.less";

const api = "/contracts/rules";
const groups = [
  "payment",
  "delivery",
  "liability",
  "termination",
  "notice",
  "dispute",
  "confidentiality",
  "ip",
  "compliance",
  "governance",
  "equity",
  "invoice",
  "tax",
  "other",
];
const levels: Level[] = ["A", "B", "C"];
interface Card {
  group: string;
  title: string;
  code: string;
  clause: string;
  triggers: string[];
  reason: string;
  scope: string;
  level: Level;
  level_b: Level | null;
  reference: string;
  suggestion: string;
  enabled: boolean;
}
interface Rule extends Card {
  id: string;
  version: string;
  builtin: boolean;
  source: "tax" | "general";
}
interface Hit {
  id: string;
  title: string;
  paragraph: number;
  start: number;
  end: number;
  level: Level;
}

function editCard(rule: Rule): Card {
  const {
    title,
    group,
    code,
    clause,
    triggers,
    scope,
    level,
    level_b,
    reason,
    suggestion,
    reference,
    enabled,
  } = rule;
  return {
    title,
    group,
    code,
    clause,
    triggers,
    scope,
    level,
    level_b,
    reason,
    suggestion,
    reference,
    enabled,
  };
}

const empty: Card = {
  title: "",
  group: "payment",
  code: "",
  clause: "",
  triggers: [],
  scope: "",
  level: "B",
  level_b: null,
  reason: "",
  suggestion: "",
  reference: "",
  enabled: true,
};

function errorKey(error: unknown) {
  const reason = parseApiError(error)?.details?.reason;
  return typeof reason === "string" &&
    [
      "rulesFull",
      "rulesUnreadable",
      "stale_version",
      "too_many_findings",
    ].includes(reason)
    ? reason
    : "rlError";
}

function grade(rule: Rule) {
  if (!rule.triggers.length) return "—";
  return (
    <span className={s.grades}>
      <b data-level={rule.level}>{rule.level}</b>
      {rule.level_b && rule.level_b !== rule.level && (
        <b data-level={rule.level_b}>{rule.level_b}</b>
      )}
    </span>
  );
}

function lead(rule: Rule) {
  const body = rule.clause.match(/^\*\*正文\*\*[：:]\s*(.+)/m)?.[1];
  return (body || rule.clause || rule.reason).slice(0, 100);
}

function Probe({ ruleId, draft }: { ruleId?: string; draft?: Card }) {
  const { t } = useTranslation(undefined, { keyPrefix: "contracts" });
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ hits: Hit[]; key: string }>();
  const [error, setError] = useState("");
  const key = JSON.stringify({ text, key: ruleId, draft });
  const lines = text.split("\n");
  const hits = result?.key === key ? result.hits : undefined;
  async function test() {
    setBusy(true);
    setResult(undefined);
    setError("");
    try {
      const hits = await request<Hit[]>(api + "/test", {
        method: "POST",
        body: key,
      });
      setResult({ hits, key });
    } catch (err) {
      setError(errorKey(err));
    } finally {
      setBusy(false);
    }
  }
  return (
    <details className={s.test}>
      <summary>
        <ChevronDown size={14} />
        {t("rlPreview")}
      </summary>
      {(ruleId || draft) && <small>{t("rlTestHere")}</small>}
      <div className={s.probe}>
        <Input.TextArea
          rows={2}
          maxLength={50000}
          value={text}
          placeholder={t("rlInput")}
          aria-label={t("rlInput")}
          onChange={(e) => setText(e.target.value)}
        />
        <Button loading={busy} disabled={!text.trim()} onClick={test}>
          {t("rlTest")}
        </Button>
      </div>
      {error && <p role="alert">{t(error)}</p>}
      {hits && (
        <div className={s.hits} role="status">
          <small>
            {hits.length ? t("rlHits", { n: hits.length }) : t("rlNoHits")}
          </small>
          {hits.map((hit) => {
            const chars = Array.from(lines[hit.paragraph]);
            return (
              <div key={hit.id}>
                <b data-level={hit.level}>{hit.level}</b>
                <span>{hit.title}</span>
                <span>
                  {hit.start > 12 && "…"}
                  {chars.slice(Math.max(0, hit.start - 12), hit.start).join("")}
                  <mark>{chars.slice(hit.start, hit.end).join("")}</mark>
                  {chars.slice(hit.end, hit.end + 12).join("")}
                  {hit.end + 12 < chars.length && "…"}
                </span>
              </div>
            );
          })}
        </div>
      )}
    </details>
  );
}

interface ViewerProps {
  rule: Rule | null;
  group: string;
  busy: boolean;
  error: string;
  close: () => void;
  save: (row: Rule | null, draft?: Card) => void;
}
function Viewer({ rule, group, busy, error, close, save }: ViewerProps) {
  const { t } = useTranslation(undefined, { keyPrefix: "contracts" });
  const [initial] = useState<Card>(() =>
    rule ? editCard(rule) : { ...empty, group },
  );
  const [card, setCard] = useState(initial);
  const [editing, setEditing] = useState(!rule);
  const [discard, setDiscard] = useState(false);
  const [copied, setCopied] = useState<boolean>();
  const change = (patch: Partial<Card>) =>
    setCard((prev) => ({ ...prev, ...patch }));
  const clean = {
    ...card,
    triggers: [...new Set(card.triggers.map((x) => x.trim()).filter(Boolean))],
  };
  const valid =
    !!(
      card.title.trim() &&
      (clean.triggers.length ? card.reason.trim() : card.clause.trim())
    ) &&
    clean.triggers.length <= 8 &&
    clean.triggers.every((s) => Array.from(s).length <= 120);
  const exit = () => {
    if (busy) return;
    if (JSON.stringify(card) !== JSON.stringify(initial)) setDiscard(true);
    else close();
  };
  const levelChoices = levels.map((value) => ({
    value,
    label: value + " · " + t(value),
  }));
  const actions = (
    <div className={s.actions}>
      {rule && !rule.builtin && (
        <Popconfirm
          title={t("rlDeleteConfirm")}
          okText={t("remove")}
          cancelText={t("cancel")}
          onConfirm={() => save(rule)}
        >
          <Button type="text" disabled={busy} danger>
            {t("rlDelete")}
          </Button>
        </Popconfirm>
      )}
      <span />
      <Button onClick={exit} disabled={busy}>
        {t(editing ? "cancel" : "rlClose")}
      </Button>
      {editing ? (
        <Button
          type="primary"
          loading={busy}
          disabled={!valid}
          onClick={() => save(rule, clean)}
        >
          {t("rlDone")}
        </Button>
      ) : (
        rule &&
        !rule.builtin && (
          <Button type="primary" onClick={() => setEditing(true)}>
            {t("rlEdit")}
          </Button>
        )
      )}
    </div>
  );
  return (
    <Drawer
      open
      width="min(640px, 100vw)"
      title={rule?.title || t("rlNew")}
      footer={actions}
      onClose={exit}
      maskClosable={!busy}
      keyboard={!busy}
    >
      <div className={s.form}>
        {error && <Alert type="error" message={t(error)} />}
        {editing ? (
          <>
            <div className={s.fields}>
              <label>
                {t("rlGroup")}
                <Select
                  aria-label={t("rlGroup")}
                  value={card.group}
                  options={groups.map((value) => ({
                    value,
                    label: t("rl" + value),
                  }))}
                  onChange={(group) => change({ group })}
                />
              </label>
              <label>
                {t("rlTitle")}
                <Input
                  maxLength={120}
                  value={card.title}
                  onChange={(e) => change({ title: e.target.value })}
                />
              </label>
            </div>
            <label>
              {t("rlClause")}
              <Input.TextArea
                rows={6}
                maxLength={8000}
                value={card.clause}
                onChange={(e) => change({ clause: e.target.value })}
              />
            </label>
            <small>{t("rlPureHint")}</small>
            <label>
              {t("rlKeywords")}
              <Input.TextArea
                rows={2}
                value={card.triggers.join("\n")}
                onChange={(e) =>
                  change({ triggers: e.target.value.split("\n") })
                }
              />
            </label>
            <small>{t("rlKeywordsHint")}</small>
            <label>
              {t("rlReason")}
              <Input.TextArea
                rows={2}
                maxLength={1000}
                value={card.reason}
                onChange={(e) => change({ reason: e.target.value })}
              />
            </label>
            {clean.triggers.length > 0 && (
              <>
                <div className={s.fields}>
                  <label>
                    {t("rlLeft")}
                    <Select
                      value={card.level}
                      options={levelChoices}
                      onChange={(level) => change({ level })}
                    />
                  </label>
                  <label>
                    {t("rlRight")}
                    <Select<Level | "">
                      value={card.level_b ?? ""}
                      options={[
                        { value: "", label: t("rlSame") },
                        ...levelChoices,
                      ]}
                      onChange={(value) => change({ level_b: value || null })}
                    />
                  </label>
                </div>
                <small>
                  {t("rlNeutral")} {t("rlTaxMode")}
                </small>
                <label>
                  {t("rlScope")}
                  <Input
                    value={card.scope}
                    maxLength={120}
                    placeholder={t("rlScopeHint")}
                    onChange={(e) => change({ scope: e.target.value })}
                  />
                </label>
                <label>
                  {t("rlSuggestion")}
                  <Input
                    value={card.suggestion}
                    maxLength={1000}
                    placeholder={t("rlSuggestHint")}
                    onChange={(e) => change({ suggestion: e.target.value })}
                  />
                </label>
                {valid && <Probe draft={clean} />}
              </>
            )}
            <label>
              {t("rlReference")}
              <Input.TextArea
                rows={2}
                value={card.reference}
                maxLength={1000}
                onChange={(e) => change({ reference: e.target.value })}
              />
            </label>
            {!valid && <small>{t("rlInvalid")}</small>}
          </>
        ) : (
          rule && (
            <>
              <div className={s.meta}>
                {rule.code && <code>{rule.code}</code>}
                {t("rl" + rule.group)} ·{" "}
                {t(rule.builtin ? "rlBuiltIn" : "rlPersonal")} ·{" "}
                {t(rule.triggers.length ? rule.source : "rlPure")}
                {grade(rule)}
              </div>
              {rule.clause && (
                <section>
                  <div className={s.actions}>
                    <strong>{t("rlClause")}</strong>
                    <Button
                      size="small"
                      icon={<Copy size={14} />}
                      onClick={async () =>
                        setCopied(await copyText(rule.clause))
                      }
                    >
                      {t(copied ? "rlCopied" : "rlCopy")}
                    </Button>
                  </div>
                  {copied === false && <p role="alert">{t("rlError")}</p>}
                  <div className={s.clause}>
                    {rule.clause.split("\n").map((line, i) => {
                      const section = line.match(/^\*\*([^*]+)\*\*[：:](.*)/);
                      return (
                        <div key={i}>
                          {section ? (
                            <>
                              <b>{section[1]}</b>
                              {section[2]}
                            </>
                          ) : (
                            line
                          )}
                        </div>
                      );
                    })}
                  </div>
                </section>
              )}
              {rule.triggers.length > 0 && (
                <>
                  <section>
                    <strong>
                      {t(rule.builtin ? "rlExamples" : "rlKeywords")}
                    </strong>
                    <p>{rule.triggers.join(" · ")}</p>
                    {rule.builtin && <small>{t("rlSourceNote")}</small>}
                  </section>
                  <Probe
                    ruleId={rule.builtin ? rule.id : undefined}
                    draft={rule.builtin ? undefined : card}
                  />
                </>
              )}
              {(["scope", "reason", "suggestion", "reference"] as const).map(
                (key, i) =>
                  rule[key] && (
                    <section key={key}>
                      <strong>
                        {t(
                          [
                            "rlScope",
                            "rlReason",
                            "rlSuggestion",
                            "rlReference",
                          ][i],
                        )}
                      </strong>
                      <p>{rule[key]}</p>
                    </section>
                  ),
              )}
            </>
          )
        )}
      </div>
      <Modal
        open={discard}
        title={t("rlDiscard")}
        onCancel={() => setDiscard(false)}
        onOk={close}
        okText={t("rlDiscardOk")}
        cancelText={t("cancel")}
      />
    </Drawer>
  );
}

export default function RulesTab() {
  const { t } = useTranslation(undefined, { keyPrefix: "contracts" });
  const [rows, setRows] = useState<Rule[]>();
  const [reload, setReload] = useState(0);
  const [error, setError] = useState("");
  const [group, setGroup] = useState("all");
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [target, setTarget] = useState<Rule | null>();
  useEffect(() => {
    let active = true;
    request<Rule[]>(api)
      .then((data) => {
        if (active) setRows(data);
      })
      .catch(() => {
        if (active) setError("rlLoadError");
      });
    return () => {
      active = false;
    };
  }, [reload]);
  const show = (row?: Rule | null) => {
    setError("");
    setTarget(row);
  };
  async function save(row: Rule | null, card?: Card) {
    if (busy || row?.builtin) return;
    setBusy(true);
    setError("");
    try {
      const endpoint = row
        ? api +
          "/" +
          encodeURIComponent(row.id) +
          "?version=" +
          encodeURIComponent(row.version)
        : api;
      const updated = await request<Rule[]>(endpoint, {
        method: row ? (card ? "PUT" : "DELETE") : "POST",
        body: card ? JSON.stringify(card) : undefined,
      });
      setRows(updated);
      if (card && target !== undefined) {
        setGroup("all");
        setQuery("");
      }
      show();
    } catch (err) {
      setError(errorKey(err));
    } finally {
      setBusy(false);
    }
  }
  async function download() {
    if (isInAppBrowser() || !rows) return;
    setBusy(true);
    setError("");
    try {
      const data = new Blob([JSON.stringify(rows, null, 2)], {
        type: "application/json;charset=utf-8",
      });
      await saveBlobAsFile(data, t("rlFile"));
    } catch {
      setError("rlError");
    } finally {
      setBusy(false);
    }
  }
  if (!rows)
    return (
      <div className={s.state}>
        {error ? (
          <Alert
            type="error"
            message={t(error)}
            action={
              <Button
                onClick={() => {
                  setError("");
                  setReload((n) => n + 1);
                }}
              >
                {t("retry")}
              </Button>
            }
          />
        ) : (
          <Spin />
        )}
      </div>
    );
  const filters = ["all", "personal", ...groups];
  const matches = (key: string, row: Rule) =>
    key === "all" || (key === "personal" ? !row.builtin : row.group === key);
  const needle = query.trim().toLowerCase();
  const visible = rows.filter(
    (row) =>
      matches(group, row) &&
      (!needle ||
        [
          row.code,
          row.id,
          row.title,
          row.clause,
          row.reason,
          row.scope,
          row.suggestion,
          row.reference,
          ...row.triggers,
        ]
          .join("\n")
          .toLowerCase()
          .includes(needle)),
  );
  return (
    <div className={s.page}>
      <div className={s.tools}>
        <p>{t("rlHint")}</p>
        <Button
          icon={<Download size={14} />}
          disabled={busy || isInAppBrowser()}
          title={isInAppBrowser() ? t("browser") : undefined}
          onClick={download}
        >
          {t("rlExport")}
        </Button>
        <Button
          type="primary"
          icon={<Plus size={15} />}
          disabled={busy}
          onClick={() => show(null)}
        >
          {t("rlNew")}
        </Button>
      </div>
      {error && target === undefined && (
        <Alert
          type="error"
          message={t(error)}
          closable
          onClose={() => setError("")}
        />
      )}
      <div className={s.filters}>
        <div className={s.chips}>
          {filters.map((key) => {
            const count = rows.filter((row) => matches(key, row)).length;
            const name =
              key === "all"
                ? "rlAll"
                : key === "personal"
                ? "rlPersonal"
                : "rl" + key;
            return (
              (count > 0 || key === group || key === "personal") && (
                <button
                  type="button"
                  key={key}
                  aria-pressed={group === key}
                  onClick={() => setGroup(key)}
                >
                  {t(name)} <span>{count}</span>
                </button>
              )
            );
          })}
        </div>
        <Input
          aria-label={t("rlFind")}
          value={query}
          placeholder={t("rlFind")}
          allowClear
          prefix={<Search size={14} />}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>
      <Probe key={rows.map((r) => r.version).join("")} />
      <div className={s.table}>
        <table>
          <thead>
            <tr>
              <th>{t("rlTitle")}</th>
              <th>{t("rlGroup")}</th>
              <th>{t("rlLevel")}</th>
              <th>{t("rlClause")}</th>
              <th>{t("rlKeywords")}</th>
              <th>{t("rlSource")}</th>
              <th>{t("rlActive")}</th>
            </tr>
          </thead>
          <tbody>
            {visible.map((row) => (
              <tr
                key={row.id}
                data-muted={!row.enabled}
                onClick={() => !busy && show(row)}
              >
                <td>
                  <button type="button" disabled={busy} title={row.title}>
                    {row.title}
                  </button>
                  {row.code && <code>{row.code}</code>}
                </td>
                <td>{t("rl" + row.group)}</td>
                <td>{grade(row)}</td>
                <td>
                  <span className={s.lead}>{lead(row)}</span>
                </td>
                <td>
                  <span className={s.lead}>
                    {row.triggers.join(" · ") || t("rlPure")}
                  </span>
                </td>
                <td>{t(row.builtin ? "rlBuiltIn" : "rlPersonal")}</td>
                <td onClick={(e) => e.stopPropagation()}>
                  {row.builtin ? (
                    <span title={t("rlSourceNote")}>{t("rlOn")}</span>
                  ) : row.triggers.length ? (
                    <Switch
                      size="small"
                      checked={row.enabled}
                      disabled={busy}
                      aria-label={
                        t(row.enabled ? "rlOff" : "rlOn") + " " + row.title
                      }
                      onChange={(enabled) =>
                        save(row, { ...editCard(row), enabled })
                      }
                    />
                  ) : (
                    "—"
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!visible.length && (
          <div className={s.state}>
            {t("rlNone")}
            <Button
              type="link"
              onClick={() => {
                setGroup("all");
                setQuery("");
              }}
            >
              {t("rlReset")}
            </Button>
          </div>
        )}
      </div>
      <div className={s.foot}>
        {t("rlCount", { shown: visible.length, total: rows.length })} ·{" "}
        {t("rlRules", {
          n: visible.filter((row) => row.enabled && row.triggers.length).length,
        })}
      </div>
      {target !== undefined && (
        <Viewer
          rule={target}
          group={groups.includes(group) ? group : "payment"}
          busy={busy}
          error={error}
          save={save}
          close={() => show()}
        />
      )}
    </div>
  );
}
