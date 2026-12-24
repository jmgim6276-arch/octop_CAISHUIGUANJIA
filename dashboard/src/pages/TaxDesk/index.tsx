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
import { advisorApi, type AdvisorStatus } from "../../api/modules/taxAdvisor";
import { customersApi, type Customer } from "../../api/modules/customers";
import { Annual, Reports } from "./Annual";
import { SmartTax } from "./SmartTax";
import { Analysis } from "./Analysis";
import { Embedded } from "./Embedded";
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

function AdvisorDesk() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const cid = params.get("customer") || "";
  const tab = tabs.find(([k]) => k === params.get("tab"))?.[0] ?? "smart-tax";
  const [status, setStatus] = useState<AdvisorStatus | null>();
  const native = isDesktopShell() && !!status?.native;
  const original = native && !params.has("tab") && !cid;
  const [visited, setVisited] = useState(false);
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
    advisorApi
      .status()
      .then((data) => {
        if (active) setStatus(data);
      })
      .catch(() => {
        if (active) setStatus(null);
      });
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
  if (isDesktopShell() && status === undefined) return <Spin />;
  return (
    <div className={styles.workspace}>
      {native && (
        <div
          className={styles.switcher + " " + DESKTOP_DRAG_REGION_CLASS}
          style={{ paddingRight: chromeEndPadValue(16) }}
        >
          <button
            type="button"
            aria-pressed={original}
            onClick={() => setParams({})}
          >
            {t("taxDesk.original")}
          </button>
          <button
            type="button"
            aria-pressed={!original}
            onClick={() => change("smart-tax")}
          >
            {t("taxDesk.connected")}
          </button>
          <span>{status?.version}</span>
        </div>
      )}
      {native && (original || visited) && <Embedded visible={original} />}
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
                  <Reports key={cid} cid={cid} />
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
                      description={t(
                        status?.native
                          ? "taxDesk.nativeHint"
                          : "taxDesk.nativeUnavailable",
                      )}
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
                      description={t(
                        status?.native
                          ? "taxDesk.nativeHint"
                          : "taxDesk.nativeUnavailable",
                      )}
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
