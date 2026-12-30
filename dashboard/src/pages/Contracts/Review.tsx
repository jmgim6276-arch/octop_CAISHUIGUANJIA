import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Alert,
  Button,
  Checkbox,
  Dropdown,
  Input,
  Modal,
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

const levels: Level[] = ["A", "B", "C"];
const change = (
  f: Finding,
  status: Decision["status"],
  replacement = "",
): Decision => ({ id: f.id, status, replacement });

function locate(
  container: HTMLElement | null,
  kind: "mark" | "card",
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
  const [active, setActive] = useState(doc.findings[0]?.id ?? "");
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
          (priority === "anyPriority" || f.level === priority),
      ),
    [doc.findings, source, priority],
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
      }
    });
  }
  function edit(f: Finding) {
    selectText(f.id);
    setDraft(f.replacement || f.suggestion);
    setEditing(f);
  }
  function accept(f: Finding) {
    selectText(f.id);
    if (f.suggestion) apply([change(f, "accepted", f.suggestion)]);
    else edit(f);
  }
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (
        busy ||
        editing ||
        exporting ||
        rescan ||
        e.ctrlKey ||
        e.metaKey ||
        e.altKey ||
        e.repeat ||
        e.isComposing
      )
        return;
      if (
        !(e.target instanceof HTMLElement) ||
        e.target.closest(
          "input,textarea,select,[contenteditable=true],[role=combobox],[role=menu],[role=dialog]",
        )
      )
        return;
      const f = ordered.find((x) => x.id === active);
      if (["j", "k"].includes(e.key)) {
        e.preventDefault();
        step(e.key === "j" ? 1 : -1);
      } else if (f && e.key === "a") accept(f);
      else if (f && e.key === "i") apply([change(f, "ignored")]);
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
  const typed =
    draft.trim().length > 0 &&
    draft !== editing?.quote &&
    !/[\t\n\r]/.test(draft);
  return (
    <>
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
        <strong title={doc.filename}>{doc.filename}</strong>
        <span className={s.client} title={doc.customer_name}>
          {doc.customer_name || t("unassigned")}
        </span>
        <span>
          {t("stance")} · {t(doc.stance)}
        </span>
        <Button
          size="small"
          type="text"
          onClick={() =>
            setRescan({
              mode: doc.mode,
              stance: doc.stance,
              customer_id: doc.customer_id,
            })
          }
          disabled={busy}
        >
          {t("rescan")}
        </Button>
        <span className={s.spacer} />
        <Checkbox
          checked={preview}
          onChange={(e) => setPreview(e.target.checked)}
        >
          {t("preview")}
        </Checkbox>
        <Checkbox
          checked={showDone}
          onChange={(e) => setShowDone(e.target.checked)}
        >
          {t("showDone")}
        </Checkbox>
        <Tooltip title={isInAppBrowser() ? t("browser") : undefined}>
          <Dropdown
            trigger={["click"]}
            disabled={busy || isInAppBrowser()}
            menu={{
              items: [
                { key: "revised", label: t("revised") },
                { key: "original", label: t("original") },
              ],
              onClick: ({ key }) =>
                key === "original" ? download(false) : setExporting(true),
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
        <aside className={s.rail} aria-label={t("findings")}>
          <div className={s.controls}>
            <div className={s.railHead}>
              <strong>
                {t("findings")} · {filtered.length}
              </strong>
              {doc.mode === "all" ? (
                <Select
                  aria-label={t("allSources")}
                  variant="borderless"
                  size="small"
                  value={source}
                  options={["all", "general", "tax"].map((v) => ({
                    value: v,
                    label: t(v === "all" ? "allSources" : v),
                  }))}
                  onChange={(v) => {
                    setSource(v);
                    setSelected([]);
                    rail.current?.scrollTo(0, 0);
                  }}
                />
              ) : (
                <span>{t(doc.mode)}</span>
              )}
              <span className={s.spacer} />
              <Dropdown
                trigger={["click"]}
                menu={{
                  selectable: true,
                  selectedKeys: [priority],
                  items: ["anyPriority", ...levels].map((v) => ({
                    key: v,
                    label: v === "anyPriority" ? t(v) : v + " · " + t(v),
                  })),
                  onClick: ({ key }) => {
                    setPriority(key);
                    setSelected([]);
                    rail.current?.scrollTo(0, 0);
                  },
                }}
              >
                <Button
                  type={priority === "anyPriority" ? "text" : "primary"}
                  size="small"
                  aria-label={t("anyPriority")}
                  icon={<ListFilter size={15} />}
                >
                  {priority === "anyPriority" ? null : priority}
                </Button>
              </Dropdown>
              <Tooltip title={t("shortcuts")}>
                <CircleHelp size={14} aria-label={t("shortcuts")} />
              </Tooltip>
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
                  disabled={busy || chosen.some((f) => !f.suggestion)}
                  onClick={() =>
                    apply(
                      chosen.map((f) => change(f, "accepted", f.suggestion)),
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
              if (!items.length || (!pending.length && !showDone)) return null;
              const ids = pending.map((f) => f.id);
              const full = ids.every((id) => selected.includes(id));
              return (
                <section key={level} data-level={level} className={s.group}>
                  <div className={s.groupHead}>
                    <b>
                      {level} · {t(level)}
                    </b>
                    <span>{t("pendingCount", { n: pending.length })}</span>
                    {pending.length > 0 && (
                      <Checkbox
                        checked={full}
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
                      onClick={() => selectText(f.id)}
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
                        <span>{t(f.source)}</span>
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
                      {f.suggestion && (
                        <button
                          type="button"
                          className={s.suggest}
                          title={t("edit")}
                          onClick={() => edit(f)}
                        >
                          <small>{t("suggestion")}</small>
                          <ins>{f.suggestion}</ins>
                        </button>
                      )}
                      <div className={s.actions}>
                        <Button
                          size="small"
                          type="primary"
                          disabled={busy}
                          onClick={() => accept(f)}
                          icon={f.suggestion ? <Check size={13} /> : undefined}
                        >
                          {t(f.suggestion ? "accept" : "write")}
                        </Button>
                        {f.suggestion && (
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
                      setSource("all");
                      setPriority("anyPriority");
                      setShowDone(true);
                    }}
                  >
                    {t("showAll")}
                  </Button>
                )}
              </div>
            )}
          </div>
        </aside>
      </div>
      <Modal
        open={!!editing}
        title={editing?.title}
        onCancel={() => setEditing(undefined)}
        onOk={() =>
          editing && typed && apply([change(editing, "accepted", draft)])
        }
        okText={t("save")}
        cancelText={t("cancel")}
        confirmLoading={busy}
        okButtonProps={{ disabled: !typed }}
      >
        {error && <Alert type="error" message={error} />}
        <p>
          {t("originalView")} · {editing?.quote}
        </p>
        <Input.TextArea
          aria-label={t("input")}
          placeholder={t("input")}
          autoSize={{ minRows: 3, maxRows: 8 }}
          maxLength={4000}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
        />
        {draft && !typed && (
          <p role="alert">
            {t(draft === editing?.quote ? "unchanged" : "invalid_replacement")}
          </p>
        )}
      </Modal>
      <Modal
        title={t("rescanTitle")}
        open={!!rescan}
        onCancel={() => setRescan(undefined)}
        onOk={() => rescan && onRescan(rescan)}
        okText={t("start")}
        cancelText={t("cancel")}
        confirmLoading={busy}
      >
        <p>{t("rescanHint")}</p>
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
    </>
  );
}
