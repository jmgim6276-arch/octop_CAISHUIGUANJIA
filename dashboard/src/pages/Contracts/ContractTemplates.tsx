import { useCallback, useEffect, useRef, useState } from "react";
import { Button, Input, Popconfirm, Spin } from "antd";
import { useTranslation } from "react-i18next";
import { request, requestUpload } from "../../api/request";
import type { ContractParagraph } from "../../api/modules/contracts";
import { parseApiError } from "../../utils/apiError";
import TemplatePaper, {
  type Occurrence,
  type Variable,
} from "./ContractTemplatesPaper";
import s from "./ContractTemplates.module.less";

interface Props {
  onDraft: (title: string, id: string) => void;
  route?: string;
  onRoute?: (step: string) => void;
  initialFile?: File;
  onFileUsed: () => void;
  onChecking: (active: boolean) => void;
}
interface Summary {
  id: string;
  title: string;
  version: string;
  contract_type: string;
  n_variables: number;
  updated_at: string;
}
interface Detail extends Summary {
  variables: Variable[];
  paragraphs: ContractParagraph[];
}

const base = "/contracts/templates";
const url = (id: string) => base + "/" + encodeURIComponent(id);
const kinds = {
  text: "tplText",
  date: "tplDate",
  amount: "tplAmount",
  number: "tplNumber",
};

function failure(err: unknown) {
  const e = parseApiError(err);
  if (e?.code === "ATTACHMENT_TOO_LARGE") return "file_too_large";
  return typeof e?.details?.reason === "string" ? e.details.reason : "failed";
}

function submit(doc: Detail, file?: File) {
  const { version, title, contract_type, variables } = doc;
  const metadata = JSON.stringify({ version, title, contract_type, variables });
  if (file) {
    const body = new FormData();
    body.set("file", file);
    body.set("metadata", metadata);
    return requestUpload<Detail>(base, body);
  }
  return request<Detail>(url(doc.id), { method: "PUT", body: metadata });
}

export default function ContractTemplates({
  onDraft,
  route = "",
  onRoute,
  initialFile,
  onFileUsed,
  onChecking,
}: Props) {
  const { t } = useTranslation(undefined, { keyPrefix: "contracts" });
  const [rows, setRows] = useState<Summary[]>();
  const [loadError, setLoadError] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [page, setPage] = useState<"list" | "upload" | "check">(
    initialFile || route === "new" ? "upload" : "list",
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [doc, setDoc] = useState<Detail>();
  const [file, setFile] = useState<File>();
  const [drag, setDrag] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const used = useRef<File>();
  const checking = page !== "list";
  useEffect(() => {
    onChecking(checking);
    return () => {
      if (checking) onChecking(false);
    };
  }, [checking, onChecking]);
  useEffect(() => {
    if (page !== "list") return;
    let alive = true;
    setLoadError(false);
    setRows(undefined);
    request<Summary[]>(base).then(
      (data) => {
        if (alive) setRows(data);
      },
      () => {
        if (alive) setLoadError(true);
      },
    );
    return () => {
      alive = false;
    };
  }, [refresh, page]);

  const preview = useCallback(async (f: File) => {
    setPage("upload");
    setDrag(false);
    setError("");
    if (!/\.docx$/i.test(f.name)) {
      setError("unsupported_type");
      return;
    }
    if (f.size > 20 * 1024 * 1024) {
      setError("file_too_large");
      return;
    }
    setBusy(true);
    try {
      const body = new FormData();
      body.set("file", f);
      const data = await requestUpload<Detail>(base + "/preview", body);
      setFile(f);
      setDoc(data);
      setPage("check");
    } catch (e) {
      setError(failure(e));
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    if (!initialFile || used.current === initialFile) return;
    used.current = initialFile;
    void preview(initialFile);
    onFileUsed();
  }, [initialFile, onFileUsed, preview]);

  useEffect(() => {
    if (!route || route === "new") return;
    let active = true;
    setBusy(true);
    request<Detail>(url(route))
      .then((data) => {
        if (active) {
          setDoc(data);
          setPage("check");
        }
      })
      .catch((e) => {
        if (active) setError(failure(e));
      })
      .finally(() => {
        if (active) setBusy(false);
      });
    return () => {
      active = false;
    };
  }, [route]);

  function go(next: "list" | "upload") {
    onRoute?.(next === "upload" ? "new" : "");
    setError("");
    setFile(undefined);
    setDoc(undefined);
    setPage(next);
  }
  async function open(id: string) {
    if (onRoute && route !== id) {
      onRoute(id);
      return;
    }
    setBusy(true);
    setError("");
    try {
      setDoc(await request<Detail>(url(id)));
      setPage("check");
    } catch (e) {
      setError(failure(e));
    } finally {
      setBusy(false);
    }
  }
  async function remove(row: Summary) {
    setBusy(true);
    setError("");
    try {
      await request(
        url(row.id) + "?version=" + encodeURIComponent(row.version),
        { method: "DELETE" },
      );
      setRows((prev) => prev?.filter((x) => x.id !== row.id));
      go("list");
    } catch (e) {
      setError(failure(e));
    } finally {
      setBusy(false);
    }
  }
  function deleteButton(row: Summary) {
    return (
      <Popconfirm
        title={t("tplDeleteConfirm")}
        okText={t("remove")}
        cancelText={t("cancel")}
        okButtonProps={{ danger: true }}
        onConfirm={() => remove(row)}
      >
        <Button
          disabled={busy}
          type="text"
          danger
          size={checking ? "middle" : "small"}
        >
          {t(checking ? "tplDelete" : "remove")}
        </Button>
      </Popconfirm>
    );
  }
  const warning = error && (
    <span role="alert" className={s.warn}>
      {t(error, { defaultValue: t("failed") })}
    </span>
  );
  if (page === "list") {
    const add = (
      <Button type="primary" disabled={busy} onClick={() => go("upload")}>
        {t("tplNew")}
      </Button>
    );
    return (
      <div className={s.library}>
        <div className={s.list}>
          <div className={s.tools}>
            {warning}
            {busy && <Spin size="small" />}
            {add}
          </div>
          {loadError ? (
            <div className={s.empty}>
              <span role="alert">{t("tplLoadError")}</span>
              <Button onClick={() => setRefresh((x) => x + 1)}>
                {t("retry")}
              </Button>
            </div>
          ) : !rows ? (
            <Spin />
          ) : !rows.length ? (
            <div className={s.empty}>
              <b>{t("tplEmpty")}</b>
              <p>{t("tplIntro")}</p>
              {add}
            </div>
          ) : (
            rows.map((row) => (
              <article key={row.id} className={s.item}>
                <b title={row.title}>{row.title}</b>
                <span>{row.contract_type || t("tplUntyped")}</span>
                <span>{t("tplCount", { n: row.n_variables })}</span>
                <time dateTime={row.updated_at}>
                  {new Date(row.updated_at).toLocaleDateString()}
                </time>
                <Button
                  disabled={busy}
                  size="small"
                  type="text"
                  onClick={() => onDraft(row.title, row.id)}
                >
                  {t("tplChat")}
                </Button>
                <Button
                  disabled={busy}
                  size="small"
                  type="text"
                  onClick={() => open(row.id)}
                >
                  {t("tplCheck")}
                </Button>
                {deleteButton(row)}
              </article>
            ))
          )}
        </div>
      </div>
    );
  }
  const steps = (
    <div className={s.steps}>
      <i data-current={!doc}>{doc ? "✓" : "1"}</i>
      {t("tplUpload")}
      <span />
      <i data-current={!!doc}>2</i>
      {t("tplCheckVars")}
    </div>
  );
  if (!doc)
    return (
      <section className={s.work}>
        <header>
          {steps}
          <Button disabled={busy} type="text" onClick={() => go("list")}>
            {t("tplBack")}
          </Button>
        </header>
        <div className={s.upload}>
          <div
            data-drag={drag}
            className={s.drop}
            onDragOver={(e) => {
              e.preventDefault();
              if (!busy) setDrag(true);
            }}
            onDragLeave={() => setDrag(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDrag(false);
              if (busy) return;
              const files = e.dataTransfer.files;
              if (files.length !== 1) setError("unsupported_type");
              else void preview(files[0]);
            }}
          >
            <span>{t("tplDrop")}</span>
            <Button
              type="primary"
              loading={busy}
              onClick={() => picker.current?.click()}
            >
              {t(busy ? "tplLoading" : "chooseFile")}
            </Button>
            <small>{t("tplInfo")}</small>
            <input
              ref={picker}
              hidden
              type="file"
              accept=".docx"
              onChange={(e) => {
                const f = e.target.files?.[0];
                e.target.value = "";
                if (f && !busy) void preview(f);
              }}
            />
          </div>
          {warning}
        </div>
      </section>
    );
  return (
    <Editor
      initial={doc}
      busy={busy}
      remove={deleteButton(doc)}
      steps={steps}
      error={error}
      clearError={() => setError("")}
      onBack={() => go(file ? "upload" : "list")}
      onSave={async (draft) => {
        setBusy(true);
        setError("");
        try {
          const updated = await submit(draft, file);
          if (file) go("list");
          else setDoc(updated);
          return updated;
        } catch (e) {
          setError(failure(e));
        } finally {
          setBusy(false);
        }
      }}
    />
  );
}

interface EditorProps {
  initial: Detail;
  steps: React.ReactNode;
  remove: React.ReactNode;
  busy: boolean;
  error: string;
  clearError: () => void;
  onBack: () => void;
  onSave: (draft: Detail) => Promise<Detail | undefined>;
}
function Editor({
  initial,
  steps,
  remove,
  busy,
  error,
  clearError,
  onBack,
  onSave,
}: EditorProps) {
  const { t } = useTranslation(undefined, { keyPrefix: "contracts" });
  const [doc, setDoc] = useState(initial);
  const [active, setActive] = useState(-1);
  const [dirty, setDirty] = useState(false);
  const [saved, setSaved] = useState(false);
  const [deleted, setDeleted] = useState<{ entry: Variable; index: number }>();
  const [warning, setWarning] = useState("");
  const root = useRef<HTMLElement>(null);
  const { variables } = doc;
  const need = variables.filter((v) => v.pending).length;
  const req = variables.filter((v) => !v.pending && v.required).length;
  const fresh = !doc.id;
  useEffect(() => {
    if (!deleted) return;
    const timer = setTimeout(() => setDeleted(undefined), 6000);
    return () => clearTimeout(timer);
  }, [deleted]);
  useEffect(() => {
    if (!dirty) return;
    function prevent(e: BeforeUnloadEvent) {
      e.preventDefault();
      e.returnValue = "";
    }
    window.addEventListener("beforeunload", prevent);
    return () => window.removeEventListener("beforeunload", prevent);
  }, [dirty]);

  function change(next: Partial<Detail>) {
    if (busy) return;
    setDoc({ ...doc, ...next });
    setDirty(true);
    setSaved(false);
    setWarning("");
    clearError();
  }
  function edit(i: number, next: Partial<Variable>) {
    change({
      variables: variables.map((v, j) => (i === j ? { ...v, ...next } : v)),
    });
  }
  function select(i: number, fromPaper = false) {
    setActive(i);
    const target = root.current?.querySelector(
      "[" + (fromPaper ? "data-row" : "data-field") + "='" + i + "']",
    );
    target?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }
  function mark(loc: Occurrence) {
    if (busy) return;
    const name = Array.from(loc.quote.trim()).slice(0, 100).join("");
    const index = variables.findIndex((v) => v.name === name);
    if (index < 0) {
      change({
        variables: [
          ...variables,
          {
            name,
            kind: "text",
            required: false,
            pending: false,
            occurrences: [loc],
          },
        ],
      });
    } else edit(index, { occurrences: [...variables[index].occurrences, loc] });
    setDeleted(undefined);
    requestAnimationFrame(() =>
      select(index < 0 ? variables.length : index, true),
    );
  }
  async function save() {
    if (!doc.title.trim()) {
      setWarning("tplMissingTitle");
      return;
    }
    const names = variables.map((v) => v.name.trim());
    if (names.includes("") || new Set(names).size !== names.length) {
      setWarning("tplNameConflict");
      return;
    }
    setWarning("");
    const updated = await onSave(doc);
    if (updated) {
      setDirty(false);
      setDeleted(undefined);
      setSaved(true);
      setDoc(updated);
    }
  }
  function undo() {
    if (!deleted || busy) return;
    const copy = variables.slice();
    copy.splice(deleted.index, 0, deleted.entry);
    change({ variables: copy });
    setActive(deleted.index);
    setDeleted(undefined);
  }
  return (
    <section className={s.work} ref={root} aria-busy={busy}>
      <header>
        {steps}
        <div className={s.summary}>
          <b>{doc.title}.docx</b> · {t("tplDetected", { n: variables.length })}
          {!!need && <span>{t("tplPendingCount", { n: need })}</span>}
        </div>
      </header>
      <div className={s.main}>
        <TemplatePaper
          paragraphs={doc.paragraphs}
          variables={variables}
          active={active}
          onMark={mark}
          onSelect={(i) => select(i, true)}
        />
        <aside className={s.side}>
          <div className={s.hint}>
            <b>{t("tplCount", { n: variables.length })}</b>
            <span>
              {t("tplStats", { req, opt: variables.length - need - req })}
              {need ? " · " + t("tplPendingCount", { n: need }) : ""}
            </span>
            <p>{t("tplHelp")}</p>
          </div>
          <div className={s.fields}>
            {!variables.length && <p>{t("tplNoVars")}</p>}
            {variables.map((v, i) => (
              <div
                className={s.field}
                key={v.occurrences[0].paragraph + "-" + v.occurrences[0].start}
                data-row={i}
                data-active={active === i}
                data-pending={v.pending}
              >
                <button type="button" onClick={() => select(i)} title={v.name}>
                  {t(kinds[v.kind])}
                </button>
                <input
                  aria-label={t("tplEdit")}
                  title={v.name}
                  value={v.name}
                  maxLength={100}
                  disabled={busy}
                  onFocus={(e) => {
                    e.currentTarget.dataset.previous = v.name;
                    select(i);
                  }}
                  onClick={() => select(i)}
                  onChange={(e) => edit(i, { name: e.target.value })}
                  onKeyDown={(e) => {
                    if (e.nativeEvent.isComposing) return;
                    if (e.key === "Escape") {
                      edit(i, {
                        name: e.currentTarget.dataset.previous ?? v.name,
                      });
                      e.currentTarget.blur();
                    } else if (e.key === "Enter") {
                      e.currentTarget.blur();
                    }
                  }}
                />
                {v.pending && <span>{t("tplPending")}</span>}
                <small>×{v.occurrences.length}</small>
                <label>
                  <input
                    type="checkbox"
                    checked={v.required}
                    disabled={busy}
                    onChange={(e) => edit(i, { required: e.target.checked })}
                  />
                  {t("tplRequired")}
                </label>
                {v.pending && (
                  <button
                    className={s.keep}
                    type="button"
                    disabled={busy}
                    onClick={() => edit(i, { pending: false })}
                  >
                    {t("tplKeep")}
                  </button>
                )}
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setDeleted({ index: i, entry: v });
                    change({ variables: variables.filter((_, j) => j !== i) });
                    setActive(-1);
                  }}
                >
                  {t("remove")}
                </button>
              </div>
            ))}
          </div>
          <div className={s.meta}>
            <label>
              {t("tplTitle")}
              <Input
                maxLength={200}
                disabled={busy}
                value={doc.title}
                onChange={(e) => change({ title: e.target.value })}
              />
            </label>
            <label>
              {t("tplType")}
              <Input
                maxLength={100}
                disabled={busy}
                value={doc.contract_type}
                onChange={(e) => change({ contract_type: e.target.value })}
              />
            </label>
          </div>
        </aside>
      </div>
      <footer>
        {warning || error ? (
          <span className={s.warn} role="alert">
            {t(warning || error, { defaultValue: t("failed") })}
          </span>
        ) : (
          saved && <span role="status">{t("tplSaved")}</span>
        )}
        {!fresh && remove}
        {fresh || dirty ? (
          <Popconfirm
            title={t(fresh ? "tplReplace" : "tplLost")}
            cancelText={t("tplKeepEditing")}
            okText={t(fresh ? "tplReplaceOk" : "tplLeaveOk")}
            onConfirm={onBack}
          >
            <Button disabled={busy}>{t(fresh ? "tplPrev" : "tplLeave")}</Button>
          </Popconfirm>
        ) : (
          <Button disabled={busy} onClick={onBack}>
            {t("tplDone")}
          </Button>
        )}
        <Button type="primary" loading={busy} onClick={save}>
          {t("tplSave")}
        </Button>
      </footer>
      {deleted && (
        <div className={s.toast} role="status">
          <span>{t("tplRemoved", { name: deleted.entry.name })}</span>
          <Button type="link" disabled={busy} onClick={undo}>
            {t("undo")}
          </Button>
        </div>
      )}
    </section>
  );
}
