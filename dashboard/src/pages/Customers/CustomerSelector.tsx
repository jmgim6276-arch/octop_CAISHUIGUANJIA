import { useEffect, useState } from "react";
import { Select } from "antd";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";
import { customersApi, type Customer } from "../../api/modules/customers";
import { selectedCustomer, selectCustomer } from "./selection";
import styles from "./index.module.less";

export default function CustomerSelector({
  agentId,
  sessionId,
  disabled = false,
}: {
  agentId: string;
  sessionId: string;
  disabled?: boolean;
}) {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const [rows, setRows] = useState<Customer[]>([]);
  const [value, setValue] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    customersApi
      .list()
      .then((r) => {
        if (active) setRows(r);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);
  useEffect(() => {
    const next = params.get("customer") ?? selectedCustomer(agentId, sessionId);
    selectCustomer(agentId, sessionId, next);
    setValue(next);
  }, [agentId, sessionId, params]);
  return (
    <div className={styles.customerSelector}>
      <span>{t("customers.currentCustomer")}</span>
      <Select
        disabled={disabled}
        aria-label={t("customers.currentCustomer")}
        allowClear
        showSearch
        optionFilterProp="label"
        value={value}
        placeholder={t("customers.noCustomerSelected")}
        onChange={(next) => {
          setValue(next ?? null);
          selectCustomer(agentId, sessionId, next ?? null);
          const updated = new URLSearchParams(params);
          updated.delete("customer");
          setParams(updated, { replace: true });
        }}
        options={rows.map((r) => ({ value: r.id, label: r.name }))}
      />
    </div>
  );
}
