import { useEffect, useId, useRef, useState } from "react";
import { Button, Input, Spin } from "antd";
import { useTranslation } from "react-i18next";
import { request, requestBlob } from "../../api/request";
import { isNotFoundApiError, parseApiError } from "../../utils/apiError";
import { isInAppBrowser } from "../../utils/inAppBrowser";
import { saveBlobAsFile } from "../../utils/saveBlobAsFile";
import type { Variable } from "./ContractTemplatesPaper";
import s from "./DraftFields.module.less";

interface Detail {
  id: string;
  version: string;
  title: string;
  variables: Variable[];
}
const kinds = {
  text: "tplText",
  date: "tplDate",
  number: "tplNumber",
  amount: "tplAmount",
};

function problem(err: unknown) {
  const reason = parseApiError(err)?.details?.reason;
  if (reason === "not_found" || isNotFoundApiError(err)) return "draftMissing";
  if (reason === "stale_version") return "draftStale";
  return typeof reason === "string" ? reason : "failed";
}

function validate(field: Variable, value: string) {
  if (field.required && !value.trim()) return "draftFill";
  if (Array.from(value).length > 4000 || /[\p{Cc}\u2028\u2029]/u.test(value))
    return "tplDraftInvalid";
  return "";
}

export default function DraftFields({ templateId }: { templateId: string }) {
  // Switching a chat/template must also discard its unsaved values and download state.
  return <DraftForm key={templateId} templateId={templateId} />;
}

function DraftForm({ templateId }: { templateId: string }) {
  const { t } = useTranslation(undefined, { keyPrefix: "contracts" });
  const prefix = useId();
  const path = "/contracts/templates/" + encodeURIComponent(templateId);
  const [template, setTemplate] = useState<Detail>();
  const [values, setValues] = useState(new Map<string, string>());
  const [reload, setReload] = useState(0);
  const [error, setError] = useState("");
  const [checking, setChecking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const download = useRef<AbortController>();
  const insideApp = isInAppBrowser();

  useEffect(() => {
    if (!templateId) {
      setError("draftMissing");
      return;
    }
    const load = new AbortController();
    request<Detail>(path, { signal: load.signal }).then(
      (doc) => {
        if (load.signal.aborted) return;
        if (doc.id !== templateId) {
          setError("draftMissing");
          return;
        }
        setTemplate(doc);
        setValues(
          (previous) =>
            new Map(
              doc.variables.map(({ name }) => [name, previous.get(name) ?? ""]),
            ),
        );
      },
      (err) => {
        if (!load.signal.aborted) setError(problem(err));
      },
    );
    return () => {
      load.abort();
      download.current?.abort();
    };
  }, [path, reload, templateId]);

  const refresh = () => {
    setTemplate(undefined);
    setChecking(false);
    setSaved(false);
    setError("");
    setReload((n) => n + 1);
  };
  const pending = template?.variables.some((v) => v.pending);
  const stale =
    error === "draftStale" ||
    error === "tplDraftUnknown" ||
    error === "tplDraftPending";
  const missing = error === "draftMissing";
  const blocked = busy || pending || stale || missing || insideApp;

  async function generate() {
    if (!template || blocked || download.current) return;
    setChecking(true);
    const entries: Array<[string, string]> = [];
    for (const [index, field] of template.variables.entries()) {
      const value = values.get(field.name) ?? "";
      if (validate(field, value)) {
        document.getElementById(prefix + "-" + index)?.focus();
        return;
      }
      if (value.trim()) entries.push([field.name, value]);
    }
    const task = new AbortController();
    download.current = task;
    setBusy(true);
    setError("");
    try {
      const blob = await requestBlob(path + "/draft", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          version: template.version,
          values: Object.fromEntries(entries),
        }),
        signal: task.signal,
      });
      if (task.signal.aborted) return;
      const name = template.title
        .replace(/\.docx$/i, "")
        .replace(/[<>:"/\\|?*\p{Cc}]/gu, "_");
      await saveBlobAsFile(blob, name + "-" + t("draftFileSuffix") + ".docx");
      if (!task.signal.aborted) setSaved(true);
    } catch (err) {
      if (!task.signal.aborted) setError(problem(err));
    } finally {
      download.current = undefined;
      if (!task.signal.aborted) setBusy(false);
    }
  }

  const warning = error && (
    <div className={s.error} role="alert">
      {error === "draftMissing" || error === "draftStale"
        ? t(error)
        : t(error, { defaultValue: t("failed") })}
    </div>
  );
  if (!template || missing)
    return (
      <div className={s.card}>
        {!error ? (
          <Spin size="small" />
        ) : (
          <>
            {warning}
            {!missing && (
              <Button size="small" onClick={refresh}>
                {t("retry")}
              </Button>
            )}
          </>
        )}
      </div>
    );
  return (
    <form
      className={s.card}
      aria-label={template.title}
      aria-busy={busy}
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        if (!saved) void generate();
      }}
    >
      <strong>{template.title}</strong>
      <p>{t("draftLocal")}</p>
      {reload > 0 && (
        <div className={s.note} role="status">
          {t("draftUpdated")}
        </div>
      )}
      {pending && (
        <div className={s.note} role="alert">
          {t("tplDraftPending")}
        </div>
      )}
      {!template.variables.length && <p>{t("draftNoVariables")}</p>}
      <div className={s.grid}>
        {template.variables.map((field, index) => {
          const id = prefix + "-" + index;
          const value = values.get(field.name) ?? "";
          const invalid = checking && validate(field, value);
          return (
            <div className={s.field} key={field.name}>
              <div>
                <label htmlFor={id}>{field.name}</label>
                <span id={id + "-meta"}>
                  {t(kinds[field.kind])} ·{" "}
                  {t(field.required ? "tplRequired" : "draftOptional")}
                  {field.pending && <em> · {t("tplPending")}</em>}
                </span>
              </div>
              <Input.TextArea
                id={id}
                autoComplete="off"
                autoSize={{ minRows: 1, maxRows: 3 }}
                disabled={blocked}
                aria-required={field.required}
                aria-invalid={!!invalid}
                aria-describedby={
                  id + "-meta" + (invalid ? " " + id + "-error" : "")
                }
                status={invalid ? "error" : undefined}
                value={value}
                onChange={(e) => {
                  setValues(new Map(values).set(field.name, e.target.value));
                  setSaved(false);
                  setError("");
                }}
              />
              {invalid && (
                <span className={s.error} role="alert" id={id + "-error"}>
                  {t(invalid)}
                </span>
              )}
            </div>
          );
        })}
      </div>
      {warning}
      {insideApp && <p role="alert">{t("browser")}</p>}
      <div className={s.actions}>
        {saved && <span role="status">{t("draftSaved")}</span>}
        {(stale || pending) && (
          <Button size="small" onClick={refresh}>
            {t("draftRefresh")}
          </Button>
        )}
        {saved ? (
          <Button
            size="small"
            disabled={blocked}
            loading={busy}
            onClick={() => void generate()}
          >
            {t("draftAgain")}
          </Button>
        ) : (
          <Button
            type="primary"
            htmlType="submit"
            disabled={blocked}
            loading={busy}
          >
            {t("draftDownload")}
          </Button>
        )}
      </div>
    </form>
  );
}
