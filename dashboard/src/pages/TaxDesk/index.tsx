import { useEffect, useState } from "react";
import { Alert, Button, Input, Modal, Select, Spin } from "antd";
import {
  Calculator,
  CalendarDays,
  Earth,
  Files,
  HeartPulse,
  ReceiptText,
  Search,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import { Navigate, useSearchParams } from "react-router-dom";
import {
  chromeEndPadValue,
  isDesktopShell,
  DESKTOP_DRAG_REGION_CLASS,
} from "../../utils/desktopChrome";
import type {
  AdvisorStatus,
  ArchiveState,
  CloudState,
} from "../../api/modules/taxAdvisor";
import { customersApi, type Customer } from "../../api/modules/customers";
import { Annual, Reports } from "./Annual";
import { SmartTax } from "./SmartTax";
import { Analysis } from "./Analysis";
import { Embedded } from "./Embedded";
import { useAdvisorStatus } from "./useAdvisorStatus";
import styles from "./index.module.less";

const tabs = [
  ["smart-tax", Calculator],
  ["financial", HeartPulse],
  ["invoice", ReceiptText],
  ["reports", Files],
  ["annual", CalendarDays],
] as const;

export default function TaxDesk() {
  const [params] = useSearchParams();
  if (params.get("tab") === "opportunities") {
    return <Navigate to="/experts" replace />;
  }
  return <AdvisorDesk />;
}

function statusMessage(status: AdvisorStatus | null) {
  if (!status) return "taxDesk.nativeRequestFailed";
  switch (status.native_reason) {
    case "not_local":
      return "taxDesk.nativeNotLocal";
    case "host_unavailable":
      return "taxDesk.nativeHostUnavailable";
    case "runtime_unavailable":
      return "taxDesk.nativeRuntimeUnavailable";
    default:
      return "taxDesk.nativeUnknown";
  }
}

function AdvisorDesk() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const cid = params.get("customer") || "";
  const tab = tabs.find(([k]) => k === params.get("tab"))?.[0] ?? "smart-tax";
  const desktop = isDesktopShell();
  const windows =
    desktop &&
    (/Windows/i.test(navigator.userAgent) ||
      navigator.platform.startsWith("Win"));
  const preferNative = windows && !params.has("tab") && !cid;
  const { status, checking, retry } = useAdvisorStatus(preferNative);
  const native = desktop && !!status?.native;
  const original = native && !params.has("tab") && !cid;
  const [visited, setVisited] = useState(false);
  const [nativeCustomer, setNativeCustomer] = useState("");
  const [nextCustomer, setNextCustomer] = useState<string>();
  const [cloud, setCloud] = useState<CloudState>("connecting");
  const [archived, setArchived] = useState<ArchiveState>();
  const [reconnect, setReconnect] = useState(0);
  useEffect(() => {
    if (original) setVisited(true);
  }, [original]);
  const [query, setQuery] = useState("");
  const [customers, setCustomers] = useState<Customer[]>();
  const [failed, setFailed] = useState(false);
  const [name, setName] = useState("");
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(false);
  useEffect(() => {
    let active = true;
    customersApi
      .list()
      .then((items) => {
        if (active) setCustomers(items);
      })
      .catch(() => {
        if (active) setFailed(true);
      });
    return () => {
      active = false;
    };
  }, []);
  const change = (tab: string, customer = cid) => {
    if (tab !== "smart-tax") setQuery("");
    setParams({ tab, ...(customer ? { customer } : {}) });
  };
  const selected = customers?.find((c) => c.id === cid);
  function showOriginal(id: string) {
    if (visited && id !== nativeCustomer) {
      setNextCustomer(id);
      return;
    }
    setNativeCustomer(id);
    setParams({});
  }
  const reportActions = {
    cid: selected?.id ?? "",
    openReports: () => change("reports"),
  };
  async function add() {
    if (!name.trim()) return;
    setError(false);
    setSaving(true);
    try {
      const c = await customersApi.save({ name: name.trim() });
      setCustomers((prev) => [c, ...(prev || [])]);
      setOpen(false);
      change(tab, c.id);
    } catch {
      setError(true);
    } finally {
      setSaving(false);
    }
  }
  if (preferNative && !native) {
    const pending = checking || status === undefined;
    return (
      <div className={styles.workspace}>
        <section className={styles.nativeGate}>
          <h2>{t("taxDesk.original")}</h2>
          <div role={pending ? "status" : "alert"}>
            {pending && <Spin size="small" />}
            {t(pending ? "taxDesk.nativeChecking" : statusMessage(status))}
          </div>
          <div>
            {!pending && (
              <Button type="primary" onClick={retry}>
                {t("taxDesk.retry")}
              </Button>
            )}
            <Button onClick={() => change("smart-tax")}>
              {t("taxDesk.connected")}
            </Button>
          </div>
        </section>
      </div>
    );
  }
  if (desktop && status === undefined) return <Spin />;
  return (
    <div className={styles.workspace}>
      {desktop && !native && (
        <Alert
          banner
          type="warning"
          showIcon
          className={styles.fallback}
          style={{ paddingRight: chromeEndPadValue(16) }}
          message={t(
            status === null
              ? "taxDesk.nativeCheckFailed"
              : "taxDesk.nativeFallback",
          )}
          action={
            <Button size="small" loading={checking} onClick={retry}>
              {t("taxDesk.retry")}
            </Button>
          }
        />
      )}
      {native && (
        <div
          className={styles.switcher + " " + DESKTOP_DRAG_REGION_CLASS}
          style={{ paddingRight: chromeEndPadValue(16) }}
        >
          <button
            type="button"
            aria-pressed={original}
            onClick={() =>
              showOriginal(original ? nativeCustomer : selected?.id ?? "")
            }
          >
            {t("taxDesk.original")}
          </button>
          <button
            type="button"
            aria-pressed={!original}
            onClick={() => change("smart-tax", original ? nativeCustomer : cid)}
          >
            {t("taxDesk.connected")}
          </button>
          {original && (
            <>
              <Select
                className={styles.archivePick}
                aria-label={t("taxDesk.nativeCustomer")}
                placeholder={t("taxDesk.autoMatch")}
                value={nativeCustomer || undefined}
                allowClear
                showSearch
                optionFilterProp="label"
                size="small"
                disabled={!customers}
                options={customers?.map((c) => ({
                  value: c.id,
                  label: c.name + (c.tax_id ? " · " + c.tax_id : ""),
                }))}
                onChange={(id?: string) => showOriginal(id || "")}
              />
              {archived && (
                <button
                  type="button"
                  className={styles.archiveNotice}
                  onClick={() => change("reports", "")}
                  aria-live="polite"
                >
                  {t("taxDesk.archiveState." + archived)}
                </button>
              )}
              <button
                type="button"
                className={styles.cloudStatus}
                title={t("taxDesk.cloudHint." + cloud)}
                disabled={cloud === "connected" || cloud === "connecting"}
                onClick={() => setReconnect((n) => n + 1)}
              >
                {t("taxDesk.cloud." + cloud)}
              </button>
            </>
          )}
          {!original && <span>{status?.version}</span>}
        </div>
      )}
      {native && (original || visited) && (
        <Embedded
          key={nativeCustomer}
          visible={original}
          customer={nativeCustomer}
          onCloud={setCloud}
          onArchive={setArchived}
          reconnect={reconnect}
        />
      )}
      {nextCustomer !== undefined && (
        <Modal
          open
          title={t("taxDesk.changeNativeCustomer")}
          okText={t("taxDesk.switchCustomer")}
          onCancel={() => setNextCustomer(undefined)}
          onOk={() => {
            setNativeCustomer(nextCustomer);
            setNextCustomer(undefined);
            setParams({});
          }}
        >
          <p>{t("taxDesk.restartWarning")}</p>
          <b>
            {customers?.find((c) => c.id === nextCustomer)?.name ||
              t("taxDesk.autoMatch")}
          </b>
        </Modal>
      )}
      {!original && (
        <>
          <header
            className={styles.header + " " + DESKTOP_DRAG_REGION_CLASS}
            style={{ paddingRight: chromeEndPadValue(16) }}
          >
            <h1>
              <Earth size={25} aria-hidden />
              {t("taxDesk.title")}
            </h1>
            <Input
              allowClear
              prefix={<Search size={16} aria-hidden />}
              className={styles.search}
              maxLength={80}
              aria-label={t("taxDesk.search")}
              placeholder={t("taxDesk.search")}
              value={query}
              onChange={(e) => {
                if (tab !== "smart-tax") change("smart-tax");
                setQuery(e.target.value);
              }}
            />
          </header>
          <div className={styles.body}>
            <nav
              className={styles.modules}
              aria-label={t("taxDesk.navigation")}
            >
              {tabs.map(([key, Icon]) => (
                <button
                  key={key}
                  type="button"
                  aria-current={tab === key ? "page" : undefined}
                  onClick={() => change(key)}
                >
                  <Icon size={20} aria-hidden />
                  {t("taxDesk." + key)}
                </button>
              ))}
            </nav>
            <div className={styles.pane}>
              <div className={styles.desk}>
                <div className={styles.tools}>
                  <h2>{t("taxDesk." + tab)}</h2>
                  {
                    <div className={styles.pick}>
                      <Select
                        allowClear
                        showSearch
                        optionFilterProp="label"
                        loading={!customers && !failed}
                        disabled={!customers || saving}
                        aria-label={t("taxDesk.customer")}
                        placeholder={t(
                          tab === "reports"
                            ? "taxDesk.all"
                            : "taxDesk.anonymous",
                        )}
                        value={selected?.id}
                        onChange={(id) => change(tab, id || "")}
                        options={customers?.map((c) => ({
                          value: c.id,
                          label: c.name,
                        }))}
                      />
                      <Button
                        disabled={!customers}
                        onClick={() => {
                          setName("");
                          setError(false);
                          setOpen(true);
                        }}
                      >
                        {t("taxDesk.add")}
                      </Button>
                    </div>
                  }
                </div>
                {(failed || !!(cid && customers && !selected)) && (
                  <Alert
                    type="error"
                    message={t("taxDesk.loadError")}
                    action={
                      cid ? (
                        <Button onClick={() => change(tab, "")}>
                          {t("taxDesk.reset")}
                        </Button>
                      ) : undefined
                    }
                  />
                )}
                {tab === "annual" && <Annual {...reportActions} />}
                {tab === "reports" && (!cid || selected) && (
                  <Reports key={cid} cid={cid} customers={customers ?? []} />
                )}
                {tab === "smart-tax" &&
                  (status === undefined ? (
                    <Spin />
                  ) : status?.calculator ? (
                    <SmartTax
                      {...reportActions}
                      query={query}
                      clearQuery={() => setQuery("")}
                    />
                  ) : (
                    <Alert
                      showIcon
                      type="info"
                      message={t(
                        status === null
                          ? "taxDesk.loadError"
                          : "taxDesk.calculatorUnavailable",
                      )}
                      description={
                        native
                          ? t("taxDesk.nativeHint")
                          : !desktop
                          ? t("taxDesk.nativeUnavailable")
                          : undefined
                      }
                      action={
                        <Button onClick={() => change("annual")}>
                          {t("taxDesk.annual")}
                        </Button>
                      }
                    />
                  ))}
                {(tab === "financial" || tab === "invoice") &&
                  (status === undefined ? (
                    <Spin />
                  ) : status?.analysis ? (
                    <Analysis key={tab} kind={tab} {...reportActions} />
                  ) : (
                    <Alert
                      type="info"
                      showIcon
                      message={t(
                        status === null
                          ? "taxDesk.loadError"
                          : "taxDesk.unavailable",
                      )}
                      description={
                        native
                          ? t("taxDesk.nativeHint")
                          : !desktop
                          ? t("taxDesk.nativeUnavailable")
                          : undefined
                      }
                    />
                  ))}
              </div>
            </div>
          </div>
          <Modal
            title={t("taxDesk.add")}
            open={open}
            okButtonProps={{ disabled: !name.trim() }}
            confirmLoading={saving}
            onOk={add}
            onCancel={() => {
              if (!saving) setOpen(false);
            }}
          >
            {error && <Alert type="error" message={t("taxDesk.addError")} />}
            <Input
              value={name}
              onChange={(e) => setName(e.target.value)}
              maxLength={128}
              placeholder={t("taxDesk.fullName")}
            />
          </Modal>
        </>
      )}
    </div>
  );
}
