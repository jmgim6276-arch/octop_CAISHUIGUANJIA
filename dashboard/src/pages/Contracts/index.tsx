import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  Button,
  ConfigProvider,
  Input,
  Popconfirm,
  Select,
  Spin,
} from "antd";
import { useSearchParams } from "react-router-dom";
import { FileText, Search, Trash2 } from "lucide-react";
import { useTranslation } from "react-i18next";
import {
  contractsApi,
  type Contract,
  type ContractOptions,
  type ContractRecord,
  type ContractDialog,
} from "../../api/modules/contracts";
import { customersApi, type Customer } from "../../api/modules/customers";
import { parseApiError } from "../../utils/apiError";
import Library from "./Library";
import Settings, { type SettingsTab } from "./Settings";
import { when } from "./when";
import Review from "./Review";
import Entry from "./Entry";
import Directory from "./Directory";
import styles from "./index.module.less";

function errorKey(err: unknown) {
  const e = parseApiError(err);
  if (e?.code === "ATTACHMENT_TOO_LARGE") return "file_too_large";
  if (e?.code === "NOT_FOUND") return "not_found";
  return typeof e?.details?.reason === "string" ? e.details.reason : "failed";
}

export default function ContractsPage() {
  const { t } = useTranslation(undefined, { keyPrefix: "contracts" });
  const [params, setParams] = useSearchParams();
  const id = params.get("id") || "";
  const templates = !id && params.get("view") === "templates";
  const [initialFile, setInitialFile] = useState<File>();
  const clearFile = useCallback(() => setInitialFile(undefined), []);
  const [prompt, setPrompt] = useState("");
  const [draftTemplate, setDraftTemplate] = useState<string>();
  const [settings, setSettings] = useState<SettingsTab>();
  const customer = params.get("customer") || "";
  const [dialogs, setDialogs] = useState<ContractDialog[]>();
  const [dialogError, setDialogError] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [selected, setSelected] = useState("");
  const [entryKey, setEntryKey] = useState(0);
  const [defaults, setDefaults] = useState<ContractOptions>({
    customer_id: "",
    stance: "甲方",
    mode: "all",
  });
  const directory = customer
    ? dialogs?.filter((d) => d.customer_id === customer)
    : dialogs;
  const current = directory?.find((d) => d.id === selected);
  const [detail, setDetail] = useState<Contract>();
  const [rows, setRows] = useState<ContractRecord[]>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [loadKey, setLoadKey] = useState(0);
  const latest = useRef(0);
  function showTemplates(file?: File) {
    const query = new URLSearchParams(params);
    query.delete("id");
    query.delete("tab");
    query.delete("template");
    query.set("view", "templates");
    if (file) query.set("template", "new");
    setError("");
    setInitialFile(file);
    setPrompt("");
    setDraftTemplate(undefined);
    setParams(query);
  }
  const open = (next: string, owner?: string) => {
    const query = new URLSearchParams(params);
    query.delete("tab");
    query.delete("template");
    query.delete("view");
    clearFile();
    setPrompt("");
    setDraftTemplate(undefined);
    if (owner !== undefined && customer) {
      if (owner) query.set("customer", owner);
      else query.delete("customer");
    }
    if (next) query.set("id", next);
    else {
      query.delete("id");
      query.set("view", "records");
    }
    setParams(query);
  };
  function switchDialog(key: string, draft = "", templateId?: string) {
    const query = new URLSearchParams(params);
    query.delete("id");
    query.delete("view");
    query.delete("tab");
    query.delete("template");
    clearFile();
    setPrompt(draft);
    setDraftTemplate(templateId);
    setSelected(key);
    setEntryKey((n) => n + 1);
    setError("");
    setParams(query);
  }
  function remember(dialog: ContractDialog) {
    setDialogs((prev) => [
      dialog,
      ...(prev || []).filter((d) => d.id !== dialog.id),
    ]);
    setSelected(dialog.id);
    setPrompt("");
    setDraftTemplate(undefined);
  }
  useEffect(() => {
    let active = true;
    setDialogError(false);
    setDialogs(undefined);
    contractsApi
      .dialogs()
      .then((result) => {
        if (active) setDialogs(result);
      })
      .catch(() => {
        if (active) setDialogError(true);
      });
    return () => {
      active = false;
    };
  }, [refresh, loadKey]);
  const showError = useCallback((reason: string) => setError(reason), []);
  useEffect(() => {
    const epoch = ++latest.current;
    setBusy(false);
    setError("");
    setDetail(undefined);
    if (!id && !templates) setRows(undefined);
    if (templates) return;
    const load = async () => {
      try {
        if (id) {
          const result = await contractsApi.get(id);
          if (latest.current === epoch) setDetail(result);
        } else {
          const result = await contractsApi.list();
          if (latest.current === epoch) setRows(result);
        }
      } catch (e) {
        if (latest.current === epoch) showError(errorKey(e));
      }
    };
    void load();
    return () => {
      latest.current = epoch + 1;
    };
  }, [id, loadKey, showError, templates]);

  async function run(action: () => Promise<void>) {
    const epoch = latest.current;
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (err) {
      if (epoch === latest.current) showError(errorKey(err));
    } finally {
      if (epoch === latest.current) setBusy(false);
    }
  }
  const create = (options: ContractOptions, file?: File, stageOnly = false) => {
    const epoch = latest.current;
    return run(async () => {
      const created = stageOnly
        ? await contractsApi.create(options, file, true)
        : await contractsApi.create(options, file);
      if (file && current && !current.record_id) {
        try {
          const linked = await contractsApi.linkRecord(current.id, created.id);
          if (latest.current === epoch) remember(linked);
        } catch {
          // The upload succeeded. Keep the review reachable, never repeat the upload automatically.
          if (latest.current === epoch) {
            setRows((prev) => [created, ...(prev || [])]);
            open("");
            showError("linkFailed");
          }
          return;
        }
      }
      if (latest.current === epoch) open(created.id, created.customer_id);
    });
  };
  const ready = id ? detail?.id === id : !!rows;
  return (
    <ConfigProvider
      button={{ autoInsertSpace: false }}
      theme={{
        token: {
          colorPrimary: "#4c6c93",
          colorLink: "#4c6c93",
          borderRadius: 7,
        },
      }}
    >
      <div className={styles.shell}>
        <Directory
          dialogs={directory}
          records={rows}
          detail={detail}
          failed={dialogError}
          retry={() => setRefresh((n) => n + 1)}
          selected={id || params.get("view") ? "" : current?.id || ""}
          list={!!id || params.get("view") === "records"}
          busy={busy}
          open={switchDialog}
          showRecords={() => {
            setError("");
            open("");
          }}
          templates={templates}
          showTemplates={() => showTemplates()}
          onSettings={() => setSettings("model")}
          remove={(key) =>
            run(async () => {
              await contractsApi.removeDialog(key);
              setDialogs((prev) => prev?.filter((d) => d.id !== key));
              if (selected === key) {
                setSelected("");
                setEntryKey((n) => n + 1);
              }
            })
          }
        />
        {settings && (
          <Settings
            initial={settings}
            defaults={defaults}
            save={setDefaults}
            close={() => setSettings(undefined)}
          />
        )}
        <div className={styles.root}>
          {error && (
            <Alert
              type="error"
              showIcon
              message={t(error, { defaultValue: t("failed") })}
              closable={ready}
              onClose={() => setError("")}
              action={
                <div className={styles.actions}>
                  {id && (
                    <Button size="small" onClick={() => open("")}>
                      {t("backList")}
                    </Button>
                  )}
                  <Button size="small" onClick={() => setLoadKey((n) => n + 1)}>
                    {t("reload")}
                  </Button>
                </div>
              }
            />
          )}
          {templates ? (
            <Library
              initialFile={initialFile}
              onFileUsed={clearFile}
              onDraft={(title, key) =>
                switchDialog("", t("fromTemplate", { title }), key)
              }
            />
          ) : !ready ? (
            !error && (
              <div className={styles.center}>
                <Spin />
              </div>
            )
          ) : id && detail ? (
            <Review
              key={id + String(detail.scanned)}
              doc={detail}
              error={error ? t(error, { defaultValue: t("failed") }) : ""}
              onBack={() => open("")}
              busy={busy}
              update={setDetail}
              run={run}
              onRescan={(options) =>
                run(async () => {
                  const epoch = latest.current;
                  if (detail.scanned === false) {
                    const scanned = await contractsApi.scan(detail, options);
                    if (epoch === latest.current) setDetail(scanned);
                    return;
                  }
                  const file = new File(
                    [await contractsApi.original(detail.id)],
                    detail.filename,
                    {
                      type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    },
                  );
                  const created = await contractsApi.create(options, file);
                  if (epoch === latest.current)
                    open(created.id, created.customer_id);
                })
              }
            />
          ) : (
            <Records
              key={customer + "-" + entryKey}
              initialPrompt={prompt}
              draftTemplate={draftTemplate}
              showTemplates={showTemplates}
              onSettings={() => setSettings("model")}
              newDialog={() => switchDialog("")}
              dialog={current}
              defaults={defaults}
              remember={remember}
              run={run}
              viewReview={open}
              initialCustomer={customer}
              rows={rows ?? []}
              busy={busy || (!dialogs && !dialogError)}
              onError={showError}
              create={create}
              open={(row) => open(row.id, row.customer_id)}
              remove={(record) =>
                run(async () => {
                  await contractsApi.remove(record.id);
                  setDialogs(
                    (prev) =>
                      prev?.map((d) =>
                        d.record_id === record.id ? { ...d, record_id: "" } : d,
                      ),
                  );
                  setRows((prev) => prev?.filter((x) => x.id !== record.id));
                })
              }
            />
          )}
        </div>
      </div>
    </ConfigProvider>
  );
}

function Records({
  initialPrompt,
  draftTemplate,
  showTemplates,
  onSettings,
  newDialog,
  dialog,
  defaults,
  remember,
  run,
  viewReview,
  initialCustomer,
  rows,
  busy,
  onError,
  create,
  open,
  remove,
}: {
  initialPrompt: string;
  draftTemplate?: string;
  showTemplates: (file?: File) => void;
  onSettings: () => void;
  newDialog: () => void;
  dialog?: ContractDialog;
  defaults: ContractOptions;
  remember: (dialog: ContractDialog) => void;
  run: (action: () => Promise<void>) => Promise<void>;
  viewReview: (id: string) => void;
  initialCustomer: string;
  rows: ContractRecord[];
  busy: boolean;
  onError: (reason: string) => void;
  create: (
    options: ContractOptions,
    file?: File,
    stageOnly?: boolean,
  ) => Promise<void>;
  open: (row: ContractRecord) => void;
  remove: (row: ContractRecord) => Promise<void>;
}) {
  const { t, i18n } = useTranslation(undefined, { keyPrefix: "contracts" });
  const [clients, setClients] = useState<Customer[]>([]);
  const [clientError, setClientError] = useState(false);
  const [options, setOptions] = useState<ContractOptions>({
    customer_id: dialog?.customer_id || initialCustomer,
    mode: dialog?.mode || defaults.mode,
    stance: dialog?.stance || defaults.stance,
  });
  const [params] = useSearchParams();
  const showRecords = params.get("view") === "records";
  const [filter, setFilter] = useState(initialCustomer || "*");
  const [query, setQuery] = useState("");
  useEffect(() => {
    let active = true;
    customersApi
      .list()
      .then((result) => {
        if (active) setClients(result);
      })
      .catch(() => {
        if (active) setClientError(true);
      });
    return () => {
      active = false;
    };
  }, []);
  const choices = [
    { label: t("unassigned"), value: "" },
    ...clients.map((c) => ({ label: c.name, value: c.id })),
  ];
  const visible = rows.filter(
    (row) =>
      (filter === "*" || filter === row.customer_id) &&
      (row.filename + " " + row.customer_name)
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  );
  if (!showRecords)
    return (
      <Entry
        initialPrompt={initialPrompt}
        draftTemplate={draftTemplate}
        showTemplates={showTemplates}
        onSettings={onSettings}
        options={options}
        setOptions={setOptions}
        clients={choices}
        clientError={clientError}
        busy={busy}
        onError={onError}
        create={create}
        dialog={dialog}
        remember={remember}
        run={run}
        viewReview={viewReview}
      />
    );
  return (
    <main className={styles.library}>
      <div className={styles.page}>
        <div className={styles.listHeader}>
          <h2>{t("records")}</h2>
          <Input
            allowClear
            prefix={<Search size={14} />}
            placeholder={t("search")}
            aria-label={t("search")}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <Select
            aria-label={t("allClients")}
            options={[{ label: t("allClients"), value: "*" }, ...choices]}
            value={filter}
            onChange={setFilter}
            showSearch
            optionFilterProp="label"
          />
        </div>
        {!visible.length && (
          <p className={styles.empty}>
            {t(rows.length ? "emptySearch" : "empty")}
            {!rows.length && (
              <Button type="link" onClick={newDialog}>
                {t("uploadFromChat")}
              </Button>
            )}
          </p>
        )}
        {[true, false].map((scanned) => {
          const group = visible.filter(
            (row) => (row.scanned !== false) === scanned,
          );
          return group.length ? (
            <section key={String(scanned)} className={styles.recordGroup}>
              <h3>
                {t(scanned ? "reviewedGroup" : "stagedGroup")} · {group.length}
              </h3>
              {group.map((row) => (
                <div key={row.id} className={styles.record}>
                  <button
                    className={styles.recordOpen}
                    onClick={() => open(row)}
                    disabled={busy}
                  >
                    <FileText size={19} />
                    <span>
                      <strong>{row.filename}</strong>
                      <small>
                        {row.customer_name || t("unassigned")} · {t(row.mode)} ·{" "}
                        {t(row.stance)}{" "}
                        {scanned && (
                          <>
                            · {t("saveNumber", { n: row.revision })}{" "}
                            {row.scan_ms != null && (
                              <>· {t("durationMs", { n: row.scan_ms })}</>
                            )}
                          </>
                        )}
                      </small>
                    </span>
                    <span className={styles.time}>
                      <span>
                        {scanned && row.top_level && (
                          <b
                            className={styles.topLevel}
                            data-level={row.top_level}
                          >
                            {t("highest", { level: row.top_level })}
                          </b>
                        )}
                        {!scanned
                          ? t("openStaged")
                          : row.manual
                          ? t("manualCount", { n: row.manual })
                          : row.count
                          ? t("pendingCount", {
                              n: row.count - row.accepted - row.ignored,
                            })
                          : t("noFindings")}
                      </span>
                      <small>{when(row.updated_at, i18n.language)}</small>
                    </span>
                  </button>
                  <Popconfirm
                    title={t("removeTitle")}
                    description={t("removeHint")}
                    okText={t("remove")}
                    cancelText={t("cancel")}
                    okButtonProps={{ danger: true }}
                    onConfirm={() => remove(row)}
                  >
                    <Button
                      type="text"
                      danger
                      aria-label={t("remove") + " " + row.filename}
                      disabled={busy}
                      icon={<Trash2 size={15} />}
                    />
                  </Popconfirm>
                </div>
              ))}
            </section>
          ) : null;
        })}
      </div>
    </main>
  );
}
