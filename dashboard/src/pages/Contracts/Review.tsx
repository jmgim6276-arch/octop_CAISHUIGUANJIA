import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Alert,
  Button,
  Checkbox,
  Dropdown,
  Input,
  Modal,
  Popconfirm,
  Popover,
  Select,
  Tooltip,
} from "antd";
import {
  ArrowLeft,
  Check,
  ChevronDown,
  ChevronUp,
  CircleHelp,
  ListFilter,
  Undo2,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import {
  contractsApi,
  type Contract,
  type ContractOptions,
  type Finding,
  type Decision,
  type Level,
} from "../../api/modules/contracts";
import { saveBlobAsFile } from "../../utils/saveBlobAsFile";
import { isInAppBrowser } from "../../utils/inAppBrowser";
import Paper from "./Paper";
import ScanOptions from "./ScanOptions";
import s from "./index.module.less";
import ReviewSelection from "./ReviewSelection";
import ReviewDrawer from "./ReviewDrawer";
import ReviewReport from "./ReviewReport";
import {
  matches,
  tiers,
  wording,
  type Passage,
  type Tier,
} from "./ReviewTools";
import r from "./Review.module.less";

const tierLabels = {
  strong: "rvStrong",
  balanced: "rvBalanced",
  soft: "rvSoft",
} as const;
const levels: Level[] = ["A", "B", "C"];
const change = (
  f: Finding,
  status: Decision["status"],
  replacement = "",
): Decision => ({ id: f.id, status, replacement });

function locate(
  container: HTMLElement | null,
  kind: "mark" | "card" | "paragraph",
  id: string,
) {
  const el = container?.querySelector<HTMLElement>(
    "[data-" + kind + '="' + CSS.escape(id) + '"]',
  );
  if (!el || !container) return;
  const rect = el.getBoundingClientRect(),
    base = container.getBoundingClientRect();
  container.scrollTop +=
    rect.top - base.top - Math.max(12, (base.height - rect.height) / 2);
  if (kind === "paragraph")
    el.animate?.(
      [{ backgroundColor: "var(--cream)" }, { backgroundColor: "transparent" }],
      { duration: 1800 },
    );
  const table = el.closest<HTMLElement>("div[data-grid]");
  if (table && table.scrollWidth > table.clientWidth) {
    const viewport = table.getBoundingClientRect();
    if (rect.left < viewport.left || rect.right > viewport.right)
      table.scrollLeft += rect.left - viewport.left - 12;
  }
}

interface Props {
  doc: Contract;
  error: string;
  update: (doc: Contract) => void;
  onBack: () => void;
  busy: boolean;
  run: (task: () => Promise<void>) => Promise<void>;
  onRescan: (values: ContractOptions) => Promise<void>;
}
export default function Review({
  doc,
  error,
  update,
  onBack,
  busy,
  run,
  onRescan,
}: Props) {
  const { t } = useTranslation(undefined, { keyPrefix: "contracts" });
  const paper = useRef<HTMLDivElement>(null);
  const rail = useRef<HTMLDivElement>(null);
  const scanned = doc.scanned !== false;
  const [active, setActive] = useState(
    doc.findings.find((f) => f.status === "pending")?.id ?? "",
  );
  const [manualEdit, setManualEdit] = useState<Passage>();
  const [context, setContext] = useState<Passage | null>();
  const [filterOpen, setFilterOpen] = useState(false);
  const [report, setReport] = useState<{
    blob: Blob;
    audience: "report" | "counterparty";
  }>();
  const [status, setStatus] = useState("rvAny");
  const [keyword, setKeyword] = useState("");
  const [choices, setChoices] = useState<Record<string, Tier>>({});
  const risk = levels.find((level) =>
    doc.findings.some((f) => f.level === level && f.status === "pending"),
  );
  const conflicts = manualEdit
    ? doc.findings.filter(
        (f) =>
          f.paragraph === manualEdit.paragraph &&
          f.start < manualEdit.end &&
          f.end > manualEdit.start,
      )
    : [];
  const proposal = (f: Finding) => wording(f, choices[f.id]);
  function chooseTier(f: Finding, tier: Tier) {
    if (!f.suggestions?.[tier]) return;
    setChoices((prev) => ({ ...prev, [f.id]: tier }));
    selectText(f.id);
  }
  function scanOptions(stance = doc.stance) {
    setRescan({ mode: doc.mode, stance, customer_id: doc.customer_id });
  }
  function clearFilters() {
    setPriority("anyPriority");
    setSource("all");
    setStatus("rvAny");
    setKeyword("");
    setShowDone(true);
    setSelected([]);
  }
  const [preview, setPreview] = useState(true);
  const [showDone, setShowDone] = useState(true);
  const [source, setSource] = useState("all");
  const [priority, setPriority] = useState("anyPriority");
  const [pane, setPane] = useState("both");
  const [editing, setEditing] = useState<Finding>();
  const [draft, setDraft] = useState("");
  const [rescan, setRescan] = useState<ContractOptions>();
  const [exporting, setExporting] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [undo, setUndo] = useState<Decision[]>([]);
  const manual = doc.findings.filter((f) => f.status === "accepted" && f.issue);
  const written = doc.accepted - manual.length;
  const filtered = useMemo(
    () =>
      doc.findings.filter(
        (f) =>
          (source === "all" || f.source === source) &&
          (status === "rvAny" || f.status === status) &&
          (!keyword.trim() || matches(f, keyword.trim())) &&
          (priority === "anyPriority" || f.level === priority),
      ),
    [doc.findings, source, priority, keyword, status],
  );
  const open = filtered.filter((f) => f.status === "pending");
  const groups = levels.map((level) => ({
    level,
    items: filtered.filter((f) => f.level === level),
  }));
  const ordered = groups.flatMap((g) =>
    g.items.filter((f) => f.status === "pending"),
  );
  const chosen = open.filter((f) => selected.includes(f.id));
  const selectCard = useCallback(
    (id: string) => {
      setActive(id);
      const item = doc.findings.find((f) => f.id === id);
      setStatus("rvAny");
      setKeyword("");
      if (item?.status !== "pending") setShowDone(true);
      if (item?.source !== source) setSource("all");
      if (item?.level !== priority) setPriority("anyPriority");
      setPane((p) => (p === "paper" ? "findings" : p));
      requestAnimationFrame(() => locate(rail.current, "card", id));
    },
    [doc.findings, source, priority],
  );
  const selectText = useCallback((id: string) => {
    setActive(id);
    locate(paper.current, "mark", id);
  }, []);
  function step(delta: number) {
    if (!ordered.length) return;
    const i = ordered.findIndex((f) => f.id === active);
    const current =
      ordered[
        i < 0
          ? delta > 0
            ? 0
            : ordered.length - 1
          : (i + delta + ordered.length) % ordered.length
      ];
    selectText(current.id);
    locate(rail.current, "card", current.id);
  }
  function jumpToText(id: string) {
    setPane((p) => (p === "findings" ? "paper" : p));
    requestAnimationFrame(() => selectText(id));
  }
  function apply(changes: Decision[], batch = false) {
    if (!changes.length) return;
    void run(async () => {
      const saved = await contractsApi.decide(doc, changes);
      update(saved);
      setEditing(undefined);
      setPreview(true);
      setSelected([]);
      setUndo(
        batch
          ? doc.findings
              .filter((f) => changes.some((x) => x.id === f.id))
              .map((f) => change(f, f.status, f.replacement))
          : [],
      );
      const firstIssue = saved.findings.find(
        (f) => f.issue && changes.some((c) => c.id === f.id),
      );
      if (firstIssue) {
        setShowDone(true);
        selectCard(firstIssue.id);
        requestAnimationFrame(() => selectText(firstIssue.id));
      } else if (changes.length === 1 && changes[0].status !== "pending") {
        const done = changes[0].id;
        const i = ordered.findIndex((f) => f.id === done);
        const next = i < 0 ? undefined : ordered[(i + 1) % ordered.length];
        if (next && next.id !== done) {
          setActive(next.id);
          requestAnimationFrame(() => locate(rail.current, "card", next.id));
        }
      }
    });
  }
  function edit(f: Finding) {
    selectText(f.id);
    setDraft(f.replacement || proposal(f));
    setEditing(f);
  }
  function accept(f: Finding) {
    selectText(f.id);
    if (proposal(f)) apply([change(f, "accepted", proposal(f))]);
    else edit(f);
  }
  function submitEdit() {
    if (!typed || busy) return;
    if (editing) {
      apply([change(editing, "accepted", draft)]);
      return;
    }
    if (!manualEdit || conflicts.length || !scanned) return;
    void run(async () => {
      const saved = await contractsApi.manual(doc, {
        ...manualEdit,
        replacement: draft,
      });
      update(saved);
      setManualEdit(undefined);
      setSelected([]);
      setUndo([]);
      clearFilters();
      setPreview(true);
      const created = saved.findings.find(
        (f) =>
          f.source === "manual" &&
          f.paragraph === manualEdit.paragraph &&
          f.start === manualEdit.start &&
          f.end === manualEdit.end,
      );
      if (created) {
        selectCard(created.id);
        requestAnimationFrame(() => selectText(created.id));
      }
    });
  }
  function openReport(audience: "report" | "counterparty") {
    if (!scanned || (audience === "counterparty" && !written)) return;
    void run(async () => {
      const blob = await contractsApi.report(doc, audience);
      setReport({ blob, audience });
    });
  }
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (
        !scanned ||
        context !== undefined ||
        manualEdit ||
        report ||
        filterOpen ||
        e.defaultPrevented ||
        e.shiftKey ||
        busy ||
        editing ||
        exporting ||
        rescan ||
        document.querySelector(
          ".ant-popover:not(.ant-popover-hidden),.ant-dropdown:not(.ant-dropdown-hidden),.ant-select-open",
        ) ||
        e.ctrlKey ||
        e.metaKey ||
        e.altKey ||
        e.repeat ||
        e.isComposing
      )
        return;
      if (
        e.target instanceof HTMLElement &&
        e.target.closest(
          "input,textarea,select,[contenteditable=true],[role=combobox],[role=menu],[role=dialog]",
        )
      )
        return;
      const f = ordered.find((x) => x.id === active);
      if (["j", "k", "ArrowDown", "ArrowUp"].includes(e.key)) {
        e.preventDefault();
        step(["j", "ArrowDown"].includes(e.key) ? 1 : -1);
      } else if (f && ["1", "2", "3"].includes(e.key)) {
        const tier = tiers[Number(e.key) - 1];
        if (f.suggestions?.[tier]) {
          e.preventDefault();
          chooseTier(f, tier);
        }
      } else if (f && (e.key === "a" || e.key === "i")) {
        e.preventDefault();
        if (e.key === "a") accept(f);
        else apply([change(f, "ignored")]);
      }
    }
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  });
  function download(revised: boolean) {
    void run(async () => {
      const blob = revised
        ? await contractsApi.revised(doc)
        : await contractsApi.original(doc.id);
      const name = revised
        ? doc.filename.replace(/\.docx$/i, "") + "-" + t("suffix") + ".docx"
        : doc.filename;
      await saveBlobAsFile(blob, name);
      setExporting(false);
    });
  }
  const reason = (f: Finding) =>
    t(f.issue || "issue", { defaultValue: t("issue") });
  const original = editing?.quote ?? manualEdit?.quote;
  const typed =
    draft.trim().length > 0 &&
    draft !== original &&
    Array.from(draft).length <= 4000 &&
    !/[\t\n\r]/.test(draft);
  const activeFilter =
    !!keyword.trim() || priority !== "anyPriority" || status !== "rvAny";
  return (
    <div className={r.review} data-review>
      <div className={s.toolbar}>
        <Button
          type="text"
          size="small"
          onClick={onBack}
          icon={<ArrowLeft size={15} />}
          disabled={busy}
        >
          {t("back")}
        </Button>
        {scanned && risk && (
          <span className={r.risk} data-level={risk} title={t("rvRiskHint")}>
            {t("rvRisk" + risk)}
          </span>
        )}
        <strong title={doc.filename}>{doc.filename}</strong>
        <span className={s.client} title={doc.customer_name}>
          {doc.customer_name || t("unassigned")}
        </span>
        <span className={r.stance}>
          {t("stance")}
          <Select
            size="small"
            variant="borderless"
            aria-label={t("stance")}
            value={doc.stance}
            disabled={busy}
            options={["甲方", "乙方", "中立"].map((value) => ({
              value,
              label: t(value),
            }))}
            onChange={(value) => scanOptions(value)}
          />
        </span>
        <Button
          size="small"
          type={scanned ? "text" : "primary"}
          onClick={() => scanOptions()}
          disabled={busy}
        >
          {t(scanned ? "rescan" : "rvReview")}
        </Button>
        <span className={s.spacer} />
        {scanned && (
          <>
            <Checkbox
              checked={preview}
              onChange={(e) => setPreview(e.target.checked)}
            >
              {t("preview")}
            </Checkbox>
            <Checkbox
              onChange={(e) => {
                setShowDone(e.target.checked);
                if (!e.target.checked && status !== "pending")
                  setStatus("rvAny");
              }}
              checked={showDone}
            >
              {t("showDone")}
            </Checkbox>
          </>
        )}
        <Tooltip title={isInAppBrowser() ? t("browser") : undefined}>
          <Dropdown
            trigger={["click"]}
            disabled={busy || isInAppBrowser()}
            menu={{
              items: [
                ...(scanned
                  ? [
                      { key: "report", label: t("rvReport") },
                      {
                        key: "counterparty",
                        label: t("rvExternal"),
                        disabled: !written,
                      },
                      { key: "revised", label: t("revised") },
                    ]
                  : []),
                { key: "original", label: t("original") },
              ],
              onClick: ({ key }) => {
                if (key === "original") download(false);
                else if (key === "revised") setExporting(true);
                else if (key === "report" || key === "counterparty")
                  openReport(key);
              },
            }}
          >
            <Button
              type="primary"
              size="small"
              disabled={busy || isInAppBrowser()}
            >
              {t("export")}
              <ChevronDown size={13} />
            </Button>
          </Dropdown>
        </Tooltip>
      </div>
      {scanned && (
        <div className={s.panes}>
          {["paper", "both", "findings"].map((p) => (
            <button
              type="button"
              key={p}
              aria-pressed={pane === p}
              onClick={() => {
                setPane(p);
                requestAnimationFrame(() => {
                  if (active) {
                    locate(rail.current, "card", active);
                    locate(paper.current, "mark", active);
                  }
                });
              }}
            >
              {t(p)}
            </button>
          ))}
        </div>
      )}
      <div className={s.split} data-pane={pane}>
        <div className={s.canvas} ref={paper}>
          <Paper
            doc={doc}
            active={active}
            preview={preview}
            onPick={selectCard}
          />
          <p className={s.paperNote}>{t("scopeNote")}</p>
        </div>
        {scanned && (
          <aside className={s.rail} aria-label={t("findings")}>
            <div className={s.controls}>
              <div className={s.railHead}>
                <strong>
                  {t("findings")} · {filtered.length}
                </strong>
                {doc.mode === "all" ||
                doc.findings.some((f) => f.source === "manual") ? (
                  <Select
                    aria-label={t("allSources")}
                    variant="borderless"
                    size="small"
                    value={source}
                    options={[
                      "all",
                      ...new Set(doc.findings.map((f) => f.source)),
                    ].map((v) => ({
                      value: v,
                      label: t(
                        v === "all"
                          ? "allSources"
                          : v === "manual"
                          ? "rvEdited"
                          : v,
                      ),
                    }))}
                    onChange={(v) => {
                      setSource(v);
                      setSelected([]);
                      if (rail.current) rail.current.scrollTop = 0;
                    }}
                  />
                ) : (
                  <span>{t(doc.mode)}</span>
                )}
                <span className={s.spacer} />
                <Popover
                  trigger="click"
                  placement="bottomRight"
                  open={filterOpen}
                  onOpenChange={setFilterOpen}
                  content={
                    <div className={r.filters}>
                      <Input
                        allowClear
                        placeholder={t("rvFilter")}
                        value={keyword}
                        aria-label={t("rvFilter")}
                        onChange={(e) => {
                          setKeyword(e.target.value);
                          setSelected([]);
                        }}
                      />
                      <Select
                        aria-label={t("anyPriority")}
                        value={priority}
                        options={["anyPriority", ...levels].map((v) => ({
                          value: v,
                          label: v === "anyPriority" ? t(v) : v + " · " + t(v),
                        }))}
                        onChange={(v) => {
                          setPriority(v);
                          setSelected([]);
                        }}
                      />
                      <Select
                        aria-label={t("rvStatus")}
                        value={status}
                        options={[
                          "rvAny",
                          "pending",
                          "accepted",
                          "ignored",
                        ].map((v) => ({ value: v, label: t(v) }))}
                        onChange={(v) => {
                          setStatus(v);
                          setSelected([]);
                          if (v !== "pending") setShowDone(true);
                        }}
                      />
                      <Button
                        type="link"
                        onClick={() => {
                          clearFilters();
                          setFilterOpen(false);
                        }}
                      >
                        {t("showAll")}
                      </Button>
                    </div>
                  }
                >
                  <Button
                    type={activeFilter ? "primary" : "text"}
                    size="small"
                    aria-label={t("anyPriority")}
                    icon={<ListFilter size={15} />}
                  />
                </Popover>
                <Popover
                  trigger={["hover", "click", "focus"]}
                  title={t("rvKeys")}
                  content={
                    <div className={r.help}>
                      <div>{t("rvKeyMove")}</div>
                      <div>{t("rvKeyVote")}</div>
                      <div>{t("rvKeyTiers")}</div>
                      <div>{t("rvSelectHint")}</div>
                    </div>
                  }
                >
                  <Button
                    type="text"
                    size="small"
                    aria-label={t("rvKeys")}
                    icon={<CircleHelp size={15} />}
                  />
                </Popover>
                <Button
                  type="text"
                  size="small"
                  aria-label={t("prev")}
                  disabled={open.length < 2}
                  onClick={() => step(-1)}
                  icon={<ChevronUp size={15} />}
                />
                <Button
                  type="text"
                  size="small"
                  aria-label={t("next")}
                  disabled={open.length < 2}
                  onClick={() => step(1)}
                  icon={<ChevronDown size={15} />}
                />
              </div>
              <div className={s.tally} role="status">
                <span>{t("localOnly")}</span>
                {doc.tax_rules && <span>{t("officialRules")}</span>}
                <span>{t("writeCount", { n: written })}</span>
                {manual.length > 0 && (
                  <button
                    type="button"
                    className={s.link}
                    onClick={() => selectCard(manual[0].id)}
                  >
                    {t("manualCount", { n: manual.length })}
                  </button>
                )}
              </div>
              {chosen.length > 0 ? (
                <div className={s.actions}>
                  <Button
                    size="small"
                    type="primary"
                    disabled={busy || chosen.some((f) => !proposal(f))}
                    onClick={() =>
                      apply(
                        chosen.map((f) => change(f, "accepted", proposal(f))),
                        true,
                      )
                    }
                  >
                    {t("batchAccept")} ({chosen.length})
                  </Button>
                  <Button
                    size="small"
                    disabled={busy}
                    onClick={() =>
                      apply(
                        chosen.map((f) => change(f, "ignored")),
                        true,
                      )
                    }
                  >
                    {t("batchIgnore")}
                  </Button>
                  <Button
                    size="small"
                    type="text"
                    onClick={() => setSelected([])}
                  >
                    {t("cancel")}
                  </Button>
                </div>
              ) : undo.length > 0 ? (
                <button
                  type="button"
                  className={s.link}
                  disabled={busy}
                  onClick={() => apply(undo)}
                >
                  {t("undoBatch")}
                </button>
              ) : null}
            </div>
            <div className={s.cards} ref={rail}>
              {groups.map(({ level, items }) => {
                const pending = items.filter((f) => f.status === "pending");
                const done = items.filter((f) => f.status !== "pending");
                if (!items.length || (!pending.length && !showDone))
                  return null;
                const ids = pending.map((f) => f.id);
                const full = ids.every((id) => selected.includes(id));
                return (
                  <section key={level} data-level={level} className={s.group}>
                    <div className={s.groupHead}>
                      <b>
                        {level} · {t(level)}
                      </b>
                      <span>{t("pendingCount", { n: pending.length })}</span>
                      {pending.length > 1 && (
                        <Popconfirm
                          title={t("rvGroupConfirm", { n: pending.length })}
                          cancelText={t("cancel")}
                          okText={t("ignore")}
                          onConfirm={() =>
                            apply(
                              pending.map((f) => change(f, "ignored")),
                              true,
                            )
                          }
                        >
                          <button
                            type="button"
                            className={s.link}
                            disabled={busy}
                          >
                            {t("rvGroupIgnore")}
                          </button>
                        </Popconfirm>
                      )}
                      {pending.length > 0 && (
                        <Checkbox
                          checked={full}
                          indeterminate={
                            !full && ids.some((id) => selected.includes(id))
                          }
                          disabled={busy}
                          onChange={() =>
                            setSelected((prev) =>
                              full
                                ? prev.filter((id) => !ids.includes(id))
                                : Array.from(new Set([...prev, ...ids])),
                            )
                          }
                        >
                          {t("selectAll")}
                        </Checkbox>
                      )}
                    </div>
                    {pending.map((f) => (
                      <article
                        key={f.id}
                        className={s.card}
                        data-card={f.id}
                        data-active={active === f.id}
                        onClick={(e) => {
                          if (
                            e.target instanceof Element &&
                            !e.target.closest("button,label,input,textarea")
                          )
                            selectText(f.id);
                        }}
                      >
                        <div className={s.cardTitle}>
                          <button
                            type="button"
                            className={s.locate}
                            title={t("locate")}
                            onClick={() => jumpToText(f.id)}
                          >
                            {f.title}
                          </button>
                          <span>
                            {t(f.source === "manual" ? "rvEdited" : f.source)}
                          </span>
                          <Checkbox
                            aria-label={t("select") + " " + f.title}
                            disabled={busy}
                            checked={selected.includes(f.id)}
                            onChange={(e) =>
                              setSelected((prev) =>
                                e.target.checked
                                  ? [...prev, f.id]
                                  : prev.filter((id) => id !== f.id),
                              )
                            }
                          />
                        </div>
                        <blockquote>
                          <b>{t("originalView")}</b>
                          {f.quote}
                        </blockquote>
                        <p>{f.reason}</p>
                        {f.suggestions &&
                          Object.keys(f.suggestions).length > 1 && (
                            <div className={r.tiers}>
                              {tiers.map(
                                (tier, i) =>
                                  f.suggestions?.[tier] && (
                                    <button
                                      type="button"
                                      key={tier}
                                      title={
                                        i + 1 + " · " + t(tierLabels[tier])
                                      }
                                      aria-pressed={
                                        proposal(f) === f.suggestions[tier]
                                      }
                                      onClick={() => chooseTier(f, tier)}
                                    >
                                      {t(tierLabels[tier])}
                                    </button>
                                  ),
                              )}
                            </div>
                          )}
                        {proposal(f) && (
                          <button
                            type="button"
                            className={s.suggest}
                            title={t("edit")}
                            onClick={() => edit(f)}
                          >
                            <small>{t("suggestion")}</small>
                            <ins>{proposal(f)}</ins>
                          </button>
                        )}
                        <div className={s.actions}>
                          <Button
                            size="small"
                            type="primary"
                            disabled={busy}
                            onClick={() => accept(f)}
                            icon={proposal(f) ? <Check size={13} /> : undefined}
                          >
                            {t(proposal(f) ? "accept" : "write")}
                          </Button>
                          {proposal(f) && (
                            <Button
                              size="small"
                              disabled={busy}
                              onClick={() => edit(f)}
                            >
                              {t("edit")}
                            </Button>
                          )}
                          <Button
                            size="small"
                            disabled={busy}
                            onClick={() => {
                              selectText(f.id);
                              setContext(f);
                            }}
                          >
                            {t("rvContext")}
                          </Button>
                          <Button
                            size="small"
                            disabled={busy}
                            onClick={() => apply([change(f, "ignored")])}
                          >
                            {t("ignore")}
                          </Button>
                        </div>
                      </article>
                    ))}
                    {showDone &&
                      done.map((f) => (
                        <div
                          key={f.id}
                          className={s.done}
                          data-card={f.id}
                          data-active={active === f.id}
                        >
                          <button
                            type="button"
                            className={s.locate}
                            onClick={() => jumpToText(f.id)}
                          >
                            <b>{f.issue ? t("manual") : t(f.status)}</b> ·{" "}
                            {f.title}
                          </button>
                          <Button
                            type="text"
                            size="small"
                            disabled={busy}
                            icon={<Undo2 size={13} />}
                            onClick={() => apply([change(f, "pending")])}
                          >
                            {t("undo")}
                          </Button>
                          {f.issue && <p role="alert">{reason(f)}</p>}
                          {active === f.id && f.status === "accepted" && (
                            <button
                              type="button"
                              className={s.suggest}
                              onClick={() => edit(f)}
                            >
                              <small>{t("edit")}</small>
                              {f.replacement}
                            </button>
                          )}
                        </div>
                      ))}
                  </section>
                );
              })}
              {(!filtered.length || (!open.length && !showDone)) && (
                <div className={s.empty}>
                  <b>
                    {t(
                      filtered.length
                        ? "allDone"
                        : doc.findings.length
                        ? "emptySearch"
                        : "noFindings",
                    )}
                  </b>
                  <p>{t("noFindingsHint")}</p>
                  {doc.findings.length > 0 && (
                    <Button
                      onClick={() => {
                        clearFilters();
                      }}
                    >
                      {t("showAll")}
                    </Button>
                  )}
                </div>
              )}
            </div>
          </aside>
        )}
      </div>
      {scanned && (
        <>
          {!busy && (
            <ReviewSelection
              paper={paper}
              paragraphs={doc.paragraphs}
              edit={(part) => {
                setManualEdit(part);
                setDraft(part.quote);
              }}
              lookup={(part) => setContext(part)}
            />
          )}
          <ReviewDrawer
            doc={doc}
            context={context}
            setContext={setContext}
            jump={(row) => {
              if (row.id) {
                selectCard(row.id);
                requestAnimationFrame(() => selectText(row.id!));
              } else {
                setPane((p) => (p === "findings" ? "paper" : p));
                requestAnimationFrame(() =>
                  locate(paper.current, "paragraph", String(row.paragraph)),
                );
              }
            }}
          />
        </>
      )}
      {report && (
        <ReviewReport
          {...report}
          busy={busy}
          error={error}
          close={() => setReport(undefined)}
          run={run}
        />
      )}
      <Modal
        open={!!editing || !!manualEdit}
        title={editing?.title ?? t("rvManualTitle")}
        onCancel={() => {
          if (!busy) {
            setEditing(undefined);
            setManualEdit(undefined);
          }
        }}
        onOk={submitEdit}
        okText={t(manualEdit ? "rvManualSave" : "save")}
        cancelText={t("cancel")}
        confirmLoading={busy}
        okButtonProps={{ disabled: !typed || !!conflicts.length }}
      >
        {error && <Alert type="error" message={error} />}
        <p className={r.original}>
          {t("originalView")} · {original}
        </p>
        {conflicts.length > 0 && (
          <Alert
            type="warning"
            message={t("manual_overlap")}
            description={conflicts.map((f) => (
              <Button
                key={f.id}
                type="link"
                size="small"
                title={t("rvEditExisting")}
                onClick={() => {
                  setManualEdit(undefined);
                  selectCard(f.id);
                  requestAnimationFrame(() => selectText(f.id));
                }}
              >
                {f.title}
              </Button>
            ))}
          />
        )}
        <Input.TextArea
          autoFocus
          disabled={!!conflicts.length || busy}
          aria-label={t("input")}
          placeholder={t("input")}
          autoSize={{ minRows: 3, maxRows: 8 }}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
        />
        {draft && !typed && draft !== original && (
          <p role="alert">
            {t(
              Array.from(draft).length > 4000
                ? "rvLimit"
                : "invalid_replacement",
            )}
          </p>
        )}
        {draft === original && editing && <p role="alert">{t("unchanged")}</p>}
      </Modal>
      <Modal
        title={t(scanned ? "rescanTitle" : "rvReview")}
        open={!!rescan}
        onCancel={() => setRescan(undefined)}
        onOk={() => rescan && onRescan(rescan)}
        okText={t(scanned ? "start" : "rvReview")}
        cancelText={t("cancel")}
        confirmLoading={busy}
      >
        <p>{t(scanned ? "rescanHint" : "scope")}</p>
        {error && <Alert type="error" message={error} />}
        {rescan && (
          <div className={s.fields}>
            <ScanOptions value={rescan} setValue={setRescan} disabled={busy} />
          </div>
        )}
      </Modal>
      <Modal
        title={t("beforeDownload")}
        open={exporting}
        onCancel={() => setExporting(false)}
        onOk={() => download(true)}
        confirmLoading={busy}
        okText={t("export")}
        okButtonProps={{ disabled: !written }}
        cancelText={t("cancel")}
      >
        <p>{t("scope")}</p>
        {error && <Alert type="error" message={error} />}
        <p>{written ? t("exportHint") : t("noWrite")}</p>
        <strong>
          {t("writeCount", { n: written })} ·{" "}
          {t("pendingCount", { n: doc.count - doc.accepted - doc.ignored })} ·{" "}
          {t("ignored")} {doc.ignored}
        </strong>
        {!!manual.length && (
          <Alert
            type="warning"
            message={t("notWritten")}
            description={
              <ul>
                {manual.map((f) => (
                  <li key={f.id}>
                    {f.title} · {reason(f)}
                  </li>
                ))}
              </ul>
            }
          />
        )}
      </Modal>
    </div>
  );
}
