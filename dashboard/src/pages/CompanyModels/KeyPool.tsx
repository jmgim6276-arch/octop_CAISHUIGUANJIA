import KeyRemark from "./KeyRemark";
import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Empty,
  Input,
  Pagination,
  Popconfirm,
  Select,
  Skeleton,
  Tag,
} from "antd";
import { useTranslation } from "react-i18next";
import {
  companyModelsApi as api,
  type CompanyModelKey,
  type KeyBinding,
  type KeyPage,
} from "../../api/modules/companyModels";
import { apiErrorMessage } from "../../utils/apiError";
import { useServerTimezone } from "../../hooks/useServerTimezone";
import { formatServerDateTime } from "../../utils/formatMessageTime";
import styles from "./index.module.less";
import KeyLifecycle from "./KeyLifecycle";

export default function KeyPool({
  refreshKey,
  catalogPublished,
  disabled,
  mutate,
  onOpenCustomer,
  lookup,
  onDirty,
  onChanged,
}: {
  refreshKey: unknown;
  catalogPublished: boolean;
  disabled: boolean;
  mutate: (work: () => Promise<unknown>) => Promise<void>;
  onOpenCustomer: (id: string) => void;
  lookup?: { keyId: string };
  onDirty: (value: boolean) => void;
  onChanged: () => void;
}) {
  const { t } = useTranslation();
  const zone = useServerTimezone();
  const [search, setSearch] = useState("");
  const [searchDraft, setSearchDraft] = useState("");
  const [lifecycle, setLifecycle] = useState("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<KeyPage | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [selected, setSelected] = useState<CompanyModelKey | null>(null);
  const [history, setHistory] = useState<KeyBinding[] | null>(null);
  const [historyError, setHistoryError] = useState("");
  const [actionKey, setActionKey] = useState<CompanyModelKey | null>(null);
  useEffect(() => {
    if (!lookup) return;
    setSearchDraft(lookup.keyId);
    setSearch(lookup.keyId);
    setLifecycle("");
    setPage(1);
    setSelected(null);
  }, [lookup]);
  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    setData(null);
    api
      .keys(search, lifecycle, (page - 1) * 25)
      .then((result) => {
        if (!active) return;
        if (result.total > 0 && result.offset >= result.total) {
          setPage(1);
          return;
        }
        setData(result);
      })
      .catch((err) => {
        if (active)
          setError(apiErrorMessage(err, t("companyModels.loadFailed"), t));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [search, lifecycle, page, refreshKey, retry, t]);
  useEffect(() => {
    let active = true;
    setHistory(null);
    setHistoryError("");
    if (selected)
      api
        .history(selected.key_id)
        .then((rows) => {
          if (active) setHistory(rows);
        })
        .catch((err) => {
          if (active)
            setHistoryError(
              apiErrorMessage(err, t("companyModels.loadFailed"), t),
            );
        });
    return () => {
      active = false;
    };
  }, [selected, refreshKey, retry, t]);
  const date = (value: number | null) =>
    value === null
      ? t("companyModels.unknown")
      : formatServerDateTime(value, zone);
  const number = (value: number | null) =>
    value === null ? t("companyModels.unknown") : value.toLocaleString();
  const canAssign = (key: CompanyModelKey) =>
    catalogPublished &&
    key.lifecycle === "available" &&
    key.enabled === 1 &&
    key.account_id === null;
  return (
    <>
      {actionKey && (
        <KeyLifecycle
          modelKey={actionKey}
          onDirty={onDirty}
          onClose={() => setActionKey(null)}
          onSaved={() => {
            setRetry((n) => n + 1);
            onChanged();
          }}
        />
      )}
      <div className={styles.fields}>
        <Input.Search
          aria-label={t("companyModels.searchKeys")}
          placeholder={t("companyModels.searchKeys")}
          allowClear
          maxLength={200}
          value={searchDraft}
          onChange={(event) => setSearchDraft(event.target.value)}
          disabled={disabled}
          onSearch={(value) => {
            setSearch(value);
            setPage(1);
          }}
        />
        <Select
          aria-label={t("companyModels.lifecycleFilter")}
          value={lifecycle}
          disabled={disabled}
          onChange={(value) => {
            setLifecycle(value);
            setPage(1);
          }}
          options={[
            { value: "", label: t("companyModels.allLifecycles") },
            ...[
              "available",
              "bound",
              "pending_retirement",
              "quarantined",
              "retired",
            ].map((value) => ({
              value,
              label: t(`companyModels.lifecycle.${value}`),
            })),
          ]}
        />
      </div>
      {!catalogPublished ? (
        <p>{t("companyModels.registrationNoCatalog")}</p>
      ) : data && !loading && !error ? (
        <p role="status">
          {t("companyModels.registrationPage", {
            ready: data.keys.filter(canAssign).length,
            shown: data.keys.length,
          })}
        </p>
      ) : null}
      {error && (
        <Alert
          type="error"
          showIcon
          message={error}
          action={
            <Button onClick={() => setRetry((n) => n + 1)}>
              {t("companyModels.refresh")}
            </Button>
          }
        />
      )}
      {loading ? (
        <Skeleton active />
      ) : data?.keys.length === 0 ? (
        <Empty description={t("companyModels.noMatchingKeys")} />
      ) : (
        <ul className={styles.rows}>
          {data?.keys.map((key) => (
            <li key={key.key_id}>
              <div>
                {key.matched_members?.map((member) => (
                  <p key={member.username + (member.masked_phone || "")}>
                    {t("companyModels.matchedMember")} {member.username}{" "}
                    {member.masked_phone} → {key.customer_name} → {key.key_id} ·{" "}
                    {t("companyModels.memberEnterpriseKey")}
                  </p>
                ))}
                {key.lifecycle === "bound" &&
                  (Boolean(key.matched_members?.length) ||
                    search.trim() === key.key_id) && (
                    <KeyRemark keyId={key.key_id} refreshKey={refreshKey} />
                  )}
                <strong>
                  {key.customer_name ||
                    t(
                      key.account_id === null
                        ? "companyModels.unbound"
                        : "companyModels.unresolvedOwner",
                    )}
                </strong>
                {key.account_id !== null && (
                  <>
                    <p>
                      {t("companyModels.ownerLogin")}:{" "}
                      {key.owner_username || t("companyModels.unknown")}
                    </p>
                    <p>
                      {t("companyModels.customerId")}: {key.account_id}
                    </p>
                  </>
                )}
                <p>
                  {t("companyModels.keyId")}: {key.key_id} · {key.workspace} ·{" "}
                  {key.region}
                </p>
                {key.description && <p>{key.description}</p>}
              </div>
              <div className={styles.actions}>
                {(key.account_id === null
                  ? key.lifecycle === "retired"
                  : ["pending_retirement", "quarantined"].includes(
                      key.lifecycle,
                    )) && (
                  <Button disabled={disabled} onClick={() => setActionKey(key)}>
                    {t(
                      key.lifecycle === "retired"
                        ? "companyModels.reuseKey"
                        : "companyModels.retireKey",
                    )}
                  </Button>
                )}
                <Tag>{t(`companyModels.lifecycle.${key.lifecycle}`)}</Tag>
                {key.account_id === null && (
                  <Tag color={canAssign(key) ? "success" : "default"}>
                    {t(
                      canAssign(key)
                        ? "companyModels.assignable"
                        : "companyModels.notAssignable",
                    )}
                  </Tag>
                )}
                <Tag>
                  {t(
                    key.enabled
                      ? "companyModels.enabled"
                      : "companyModels.disabled",
                  )}
                </Tag>
                <Button disabled={disabled} onClick={() => setSelected(key)}>
                  {t("companyModels.bindingHistory")}
                </Button>
                {key.account_id && key.ownership_status === "bound" && (
                  <Button
                    disabled={disabled}
                    onClick={() => onOpenCustomer(key.account_id!)}
                  >
                    {t("companyModels.openCustomer")}
                  </Button>
                )}
                {["available", "bound"].includes(key.lifecycle) && (
                  <Popconfirm
                    title={t(
                      key.enabled
                        ? "companyModels.disableConfirm"
                        : "companyModels.enableConfirm",
                    )}
                    onConfirm={() =>
                      mutate(() => api.setKeyEnabled(key.key_id, !key.enabled))
                    }
                  >
                    <Button disabled={disabled} danger={Boolean(key.enabled)}>
                      {t(
                        key.enabled
                          ? "companyModels.disable"
                          : "companyModels.enable",
                      )}
                    </Button>
                  </Popconfirm>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {data && (
        <Pagination
          current={page}
          pageSize={25}
          total={data.total}
          showSizeChanger={false}
          disabled={disabled || loading}
          onChange={setPage}
        />
      )}
      {selected && (
        <section aria-label={t("companyModels.bindingHistory")}>
          <div className={styles.toolbar}>
            <h2>
              {t("companyModels.bindingHistory")} · {selected.key_id}
            </h2>
            <Button onClick={() => setSelected(null)}>
              {t("companyModels.closeHistory")}
            </Button>
          </div>
          {selected.ownership_status === "bound" && (
            <KeyRemark
              key={selected.key_id}
              keyId={selected.key_id}
              refreshKey={refreshKey}
            />
          )}
          {historyError ? (
            <Alert
              type="error"
              showIcon
              message={historyError}
              action={
                <Button onClick={() => setRetry((n) => n + 1)}>
                  {t("companyModels.refresh")}
                </Button>
              }
            />
          ) : history === null ? (
            <Skeleton active />
          ) : history.length === 0 ? (
            <Empty description={t("companyModels.noBindingHistory")} />
          ) : (
            <ul className={styles.rows}>
              {history.map((row) => (
                <li key={row.binding_id}>
                  <div>
                    <strong>
                      {row.customer_name} ·{" "}
                      {row.owner_username || t("companyModels.unknown")}
                    </strong>
                    <p>
                      {t("companyModels.customerId")}: {row.account_id}
                    </p>
                    <p>
                      {t("companyModels.bindingReference")} · {row.binding_id}
                    </p>
                    <p>
                      {t("companyModels.bindingPeriod", {
                        start: date(row.bound_at),
                        end:
                          row.closed_at === null
                            ? t("companyModels.currentBinding")
                            : date(row.closed_at),
                      })}
                    </p>
                    <p>
                      {t("companyModels.usageBoundaries", {
                        baseline: number(row.usage_baseline),
                        final: number(row.final_usage),
                      })}
                    </p>
                    {row.reported_tokens != null && (
                      <p>
                        {t("companyModels.bindingReported", {
                          tokens: row.reported_tokens.toLocaleString(),
                        })}
                      </p>
                    )}
                    {row.closure_note && <p>{row.closure_note}</p>}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </>
  );
}
