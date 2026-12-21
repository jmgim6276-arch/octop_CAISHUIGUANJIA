import { useEffect, useState } from "react";
import { Alert, Button, Input, Modal, Select, Tabs } from "antd";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";
import PageShell from "../../layouts/PageShell";
import { customersApi, type Customer } from "../../api/modules/customers";
import { Annual, Reports } from "./Annual";
import { Opportunities } from "./Opportunity";
import styles from "./index.module.less";

const tabs = ["annual", "reports", "opportunities"];

export default function TaxDesk() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const cid = params.get("customer") || "";
  const tab = tabs.find((k) => k === params.get("tab")) || "annual";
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
  const change = (tab: string, customer = cid) =>
    setParams({ tab, ...(customer ? { customer } : {}) });
  const selected = customers?.find((c) => c.id === cid);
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
  return (
    <PageShell
      title={t("taxDesk.title")}
      subtitle={t("taxDesk.subtitle")}
      stackActionsOnMobile
      actions={
        <div className={styles.pick}>
          <Select
            allowClear
            showSearch
            optionFilterProp="label"
            loading={!customers && !failed}
            disabled={!customers || saving}
            aria-label={t("taxDesk.customer")}
            placeholder={t(
              "taxDesk." +
                (tab === "annual"
                  ? "anonymous"
                  : tab === "reports"
                  ? "all"
                  : "batch"),
            )}
            value={selected?.id}
            onChange={(id) => change(tab, id || "")}
            options={customers?.map((c) => ({ value: c.id, label: c.name }))}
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
    >
      <div className={styles.desk}>
        <Tabs
          items={tabs.map((key) => ({ key, label: t("taxDesk." + key) }))}
          activeKey={tab}
          onChange={(key) => change(key)}
        />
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
        {tab === "annual" ? (
          <Annual
            cid={selected?.id || ""}
            openReports={() => change("reports")}
          />
        ) : !cid || selected ? (
          tab === "reports" ? (
            <Reports key={cid} cid={cid} />
          ) : (
            <Opportunities key={cid} cid={cid} />
          )
        ) : null}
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
    </PageShell>
  );
}
