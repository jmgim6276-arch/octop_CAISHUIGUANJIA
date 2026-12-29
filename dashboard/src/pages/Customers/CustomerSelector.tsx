import { useEffect, useRef, useState } from "react";
import { Building2, Check, Unlink } from "lucide-react";
import { App, Popover, Select, Tooltip } from "antd";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";
import { customersApi, type Customer } from "../../api/modules/customers";
import { selectedCustomer, selectCustomer } from "./selection";
import SearchablePickerPanel, {
  pickerStyles,
} from "../../components/ChatPicker/SearchablePickerPanel";
import { moveComposerFocus } from "../Chat/components/ChatInputPickerFocus";
import chatStyles from "../Chat/index.module.less";
import styles from "./index.module.less";

export default function CustomerSelector({
  agentId,
  sessionId,
  disabled = false,
  compact = false,
  onSelectedNameChange,
}: {
  agentId: string;
  sessionId: string;
  disabled?: boolean;
  compact?: boolean;
  onSelectedNameChange?: (name: string | null) => void;
}) {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const [rows, setRows] = useState<Customer[]>([]);
  const { modal } = App.useApp();
  const [open, setOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const pickerRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const frame = requestAnimationFrame(
      () =>
        pickerRef.current
          ?.querySelector("input")
          ?.focus({ preventScroll: true }),
    );
    return () => cancelAnimationFrame(frame);
  }, [open]);
  const value = params.get("customer") ?? selectedCustomer(agentId, sessionId);
  const selectedName = rows.find((row) => row.id === value)?.name ?? null;
  useEffect(() => {
    onSelectedNameChange?.(selectedName);
  }, [onSelectedNameChange, selectedName]);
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
    selectCustomer(agentId, sessionId, value);
    setOpen(false);
  }, [agentId, sessionId, value]);

  const choose = (next: string | null) => {
    setOpen(false);
    if (next === value) return;
    const apply = () => {
      selectCustomer(agentId, sessionId, next);
      const updated = new URLSearchParams(params);
      updated.delete("customer");
      setParams(updated, { replace: true });
    };
    if (!compact || sessionId === "__empty__") {
      apply();
      return;
    }
    const name = rows.find((row) => row.id === next)?.name;
    modal.confirm({
      title: t("customers.switchTitle", "切换当前对话的客户？"),
      content: t(
        "customers.switchDetail",
        "历史消息仍会保留在当前对话中。切换客户前，请确认可以继续使用这些内容。",
      ),
      okText: name
        ? t("customers.switchTo", { name, defaultValue: "切换到 {{name}}" })
        : t("customers.clearSelection", "不关联客户"),
      cancelText: t("common.cancel"),
      onOk: apply,
    });
  };

  if (!compact)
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
          onChange={(next) => choose(next ?? null)}
          options={rows.map((r) => ({ value: r.id, label: r.name }))}
        />
      </div>
    );
  const label = selectedName
    ? t("customers.currentCustomer") + " · " + selectedName
    : t("customers.choose", "选择客户");
  return (
    <Popover
      trigger="click"
      placement="topLeft"
      arrow={false}
      open={open && !disabled}
      onOpenChange={setOpen}
      destroyOnHidden
      overlayClassName={chatStyles.plusMenuPopover}
      content={
        <div
          ref={pickerRef}
          role="dialog"
          aria-label={label}
          className={chatStyles.plusFlyoutPanelInPlace}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              event.preventDefault();
              event.stopPropagation();
              setOpen(false);
              triggerRef.current?.focus();
            } else moveComposerFocus(event);
          }}
        >
          <SearchablePickerPanel
            width="narrow"
            items={rows}
            filterFn={(customer, query) =>
              [
                customer.name,
                customer.tax_id,
                customer.contact,
                ...(customer.aliases ?? []),
              ].some((part) => part?.toLowerCase().includes(query))
            }
            searchPlaceholder={t("customers.search")}
            emptyMessage={
              rows.length ? t("customers.noMatches") : t("customers.empty")
            }
            renderItem={(row) => (
              <button
                className={chatStyles.mobileOverflowItem}
                type="button"
                aria-pressed={value === row.id}
                onClick={() => choose(row.id)}
              >
                <Building2 size={16} />
                <span className={pickerStyles.itemText}>
                  <span className={pickerStyles.itemName}>{row.name}</span>
                  {row.contact && (
                    <span className={pickerStyles.itemDesc}>{row.contact}</span>
                  )}
                </span>
                {value === row.id && <Check size={16} />}
              </button>
            )}
            footerIcon={<Unlink size={15} />}
            footerLabel={t("customers.clearSelection", "不关联客户")}
            onFooterClick={() => choose(null)}
          />
        </div>
      }
    >
      <Tooltip title={label} mouseEnterDelay={0.4}>
        <button
          ref={triggerRef}
          type="button"
          className={[
            chatStyles.secondaryBtn,
            value && chatStyles.secondaryBtnActive,
          ]
            .filter(Boolean)
            .join(" ")}
          disabled={disabled}
          aria-label={label}
          aria-haspopup="dialog"
          aria-expanded={open}
          data-testid="composer-customer"
        >
          <Building2 size={17} />
        </button>
      </Tooltip>
    </Popover>
  );
}
