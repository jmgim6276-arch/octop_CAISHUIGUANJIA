import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  Button,
  ConfigProvider,
  Empty,
  Input,
  Popconfirm,
  Select,
  Skeleton,
  Tabs,
  Tag,
  Typography,
} from "antd";
import { ArrowLeft, LogOut, Plus, RefreshCw, Search } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import ProductBrand from "../../components/ProductBrand";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import { useServerTimezone } from "../../hooks/useServerTimezone";
import { useIsMobile } from "../../hooks/useIsMobile";
import { useTheme } from "../../context/ThemeContext";
import {
  companyAccountsApi,
  type CompanyAccount,
  type CompanyDevice,
  type CompanyMember,
} from "../../api/modules/companyAccounts";
import { authApi } from "../../api/modules/auth";
import { clearAuthToken } from "../../api/request";
import { apiErrorMessage } from "../../utils/apiError";
import { formatServerDateTime } from "../../utils/formatMessageTime";
import AccountForms, { type AccountForm } from "./AccountForms";
import OriginVerification from "./OriginVerification";
import CompanyContentPanel from "../CompanyContent";
import CompanyProgramPanel from "../CompanyProgram";
import CompanyModelsPanel from "../CompanyModels";
import { CustomerUsage } from "../CompanyModels/CustomerUsage";
import styles from "./index.module.less";

export default function CompanyAccountsPage() {
  const { t } = useTranslation();
  const user = useCurrentUser();
  const navigate = useNavigate();
  const zone = useServerTimezone();
  const mobile = useIsMobile();
  const { isDark } = useTheme();
  const operator = user?.role === "admin";
  const [section, setSection] = useState("accounts");
  const [contentDirty, setContentDirty] = useState(false);
  const [accounts, setAccounts] = useState<CompanyAccount[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [devices, setDevices] = useState<CompanyDevice[]>([]);
  const [deviceError, setDeviceError] = useState("");
  const [deviceLoading, setDeviceLoading] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState("all");
  const [operation, setOperation] = useState<AccountForm | null>(null);
  const [originReview, setOriginReview] = useState<{
    account: CompanyAccount;
    member: CompanyMember;
  } | null>(null);
  const currentSelection = useRef(selected);
  currentSelection.current = selected;
  const account = accounts.find((a) => a.account_id === selected);
  const ownSeat = account?.members.find((m) => m.user_id === user?.id);
  const canManage = operator || ownSeat?.kind === "owner";
  const loginName = (a: CompanyAccount) =>
    a.members.find((m) => m.kind === "owner")?.username || a.name;
  const load = useCallback(async () => {
    setError("");
    try {
      const result = await companyAccountsApi.list();
      setAccounts(result);
      if (!operator && result.length === 1) setSelected(result[0].account_id);
    } catch (err) {
      setError(apiErrorMessage(err, t("companyAccounts.loadFailed"), t));
    } finally {
      setLoading(false);
    }
  }, [t, operator]);
  useEffect(() => {
    void load();
  }, [load]);
  const loadDevices = useCallback(async () => {
    if (!selected || !canManage) return;
    setDeviceLoading(true);
    setDeviceError("");
    try {
      const result = await companyAccountsApi.devices(selected);
      if (currentSelection.current === selected) setDevices(result);
    } catch (err) {
      if (currentSelection.current === selected)
        setDeviceError(
          apiErrorMessage(err, t("companyAccounts.loadFailed"), t),
        );
    } finally {
      if (currentSelection.current === selected) setDeviceLoading(false);
    }
  }, [selected, canManage, t]);
  useEffect(() => {
    setDevices([]);
    void loadDevices();
  }, [loadDevices]);
  const mutate = async (fn: () => Promise<unknown>, refreshDevices = false) => {
    setBusy(true);
    setError("");
    try {
      await fn();
      await load();
      if (refreshDevices) await loadDevices();
    } catch (err) {
      setError(apiErrorMessage(err, t("companyAccounts.saveFailed"), t));
    } finally {
      setBusy(false);
    }
  };
  const signOut = async () => {
    await authApi.logout();
    clearAuthToken();
    navigate("/login", { replace: true });
  };
  const status = (a: CompanyAccount) =>
    !a.enabled
      ? "disabled"
      : !a.active
      ? a.license_type === "trial"
        ? "trialExpired"
        : "expired"
      : a.license_type === "trial"
      ? "trial"
      : "active";
  const rows = accounts.filter(
    (a) =>
      (filter === "all" ||
        (filter === "modelRestoration"
          ? !!a.model_restoration_task
          : status(a) === filter)) &&
      `${a.name} ${a.contact} ${a.members.map((m) => m.username).join(" ")}`
        .toLowerCase()
        .includes(search.toLowerCase()),
  );
  const badge = (a: CompanyAccount) => (
    <Tag className={a.active ? styles.activeStatus : undefined}>
      {t(`companyAccounts.${status(a)}`)}
    </Tag>
  );
  const date = (value: number) => formatServerDateTime(value, zone);
  const memberActions = (m: CompanyMember) =>
    canManage &&
    (operator || m.kind !== "owner") &&
    account && (
      <div className={styles.actions}>
        <Tag>{t(`companyMembership.origin_${m.origin || "unknown"}`)}</Tag>
        {operator && (m.origin || "unknown") === "unknown" && (
          <Button
            disabled={busy}
            onClick={() => setOriginReview({ account, member: m })}
          >
            {t("companyMembership.verifyOrigin")}
          </Button>
        )}
        <Button
          onClick={() => setOperation({ kind: "reset", account, member: m })}
          disabled={busy}
        >
          {t("companyAccounts.resetPassword")}
        </Button>
        <Popconfirm
          title={t(
            m.enabled
              ? "companyAccounts.disableMemberConfirm"
              : "companyAccounts.enableMemberConfirm",
            { name: m.username },
          )}
          onConfirm={() =>
            mutate(
              () =>
                companyAccountsApi.setMemberEnabled(
                  account.account_id,
                  m.member_id,
                  !m.enabled,
                ),
              true,
            )
          }
        >
          <Button danger={Boolean(m.enabled)} disabled={busy}>
            {t(
              m.enabled ? "companyAccounts.disable" : "companyAccounts.enable",
            )}
          </Button>
        </Popconfirm>
      </div>
    );
  return (
    <ConfigProvider
      theme={{
        token: isDark
          ? {
              colorPrimary: "#f08b9a",
              colorTextLightSolid: "#111827",
              colorError: "#ffa6a3",
              colorTextPlaceholder: "#aeb3bf",
              colorTextDescription: "#aeb3bf",
            }
          : {
              colorPrimary: "#b83a50",
              colorError: "#b42336",
              colorTextPlaceholder: "#626976",
              colorTextDescription: "#4b5563",
            },
      }}
    >
      <div className={styles.page}>
        <header className={styles.header}>
          <ProductBrand />
          <div className={styles.headerActions}>
            <span className={styles.signedIn}>
              {user?.display_name || user?.username}
            </span>
            <Button onClick={() => setOperation({ kind: "password" })}>
              {t("companyAccounts.changePassword")}
            </Button>
            <Button icon={<LogOut size={16} />} onClick={() => void signOut()}>
              {t("companyAccounts.signOut")}
            </Button>
          </div>
        </header>
        <main className={styles.main}>
          {operator && (
            <Tabs
              activeKey={section}
              onChange={setSection}
              items={[
                {
                  key: "accounts",
                  label: t("companyContent.accountTab"),
                  disabled: contentDirty,
                },
                {
                  key: "content",
                  label: t("companyContent.title"),
                  disabled: contentDirty,
                },
                {
                  key: "program",
                  label: t("programUpdates.adminTitle"),
                  disabled: contentDirty,
                },
                {
                  key: "models",
                  label: t("companyModels.title"),
                  disabled: contentDirty,
                },
              ]}
            />
          )}
          {operator && section === "models" ? (
            <CompanyModelsPanel
              onDirty={setContentDirty}
              initialAccountId={selected || undefined}
            />
          ) : operator && section === "program" ? (
            <CompanyProgramPanel onDirty={setContentDirty} />
          ) : operator && section === "content" ? (
            <CompanyContentPanel onDirty={setContentDirty} />
          ) : (
            <>
              <div className={styles.titleRow}>
                <div>
                  <h1>
                    {t(
                      operator
                        ? "companyAccounts.consoleTitle"
                        : "companyAccounts.myAccount",
                    )}
                  </h1>
                  <p className={styles.muted}>
                    {t(
                      operator
                        ? "companyAccounts.approvalHint"
                        : "companyAccounts.customerHint",
                    )}
                  </p>
                </div>
              </div>
              {error && (
                <Alert
                  type="error"
                  showIcon
                  message={error}
                  action={
                    <Button onClick={() => void load()}>
                      {t("companyAccounts.retry")}
                    </Button>
                  }
                  className={styles.alert}
                />
              )}
              {loading ? (
                <div
                  className={styles.workspace}
                  role="status"
                  aria-label={t("companyAccounts.loading")}
                  aria-busy="true"
                >
                  <section className={styles.ledger}>
                    <Skeleton.Input active block />
                    {[0, 1, 2].map((key) => (
                      <div key={key} className={styles.skeletonRow}>
                        <Skeleton
                          active
                          title={{ width: "60%" }}
                          paragraph={{ rows: 2 }}
                        />
                      </div>
                    ))}
                  </section>
                  {!mobile && (
                    <section className={styles.detail}>
                      <Skeleton
                        active
                        title={{ width: "60%" }}
                        paragraph={{ rows: 8 }}
                      />
                    </section>
                  )}
                </div>
              ) : (
                <div
                  className={`${styles.workspace} ${
                    !operator ? styles.ownAccount : ""
                  }`}
                >
                  {operator && (!mobile || !account) && (
                    <section
                      className={styles.ledger}
                      aria-label={t("companyAccounts.customerList")}
                    >
                      <div className={styles.filters}>
                        <Input
                          prefix={<Search size={16} />}
                          aria-label={t("companyAccounts.search")}
                          placeholder={t("companyAccounts.search")}
                          value={search}
                          onChange={(e) => setSearch(e.target.value)}
                          allowClear
                        />
                        <Select
                          aria-label={t("companyAccounts.statusFilter")}
                          value={filter}
                          onChange={setFilter}
                          options={[
                            "all",
                            "modelRestoration",
                            "trial",
                            "active",
                            "trialExpired",
                            "expired",
                            "disabled",
                          ].map((value) => ({
                            value,
                            label: t(`companyAccounts.${value}`),
                          }))}
                        />
                        <Button
                          aria-label={t("companyAccounts.refresh")}
                          icon={<RefreshCw size={16} />}
                          onClick={() => void load()}
                          disabled={busy}
                        />
                      </div>
                      <p className={styles.count}>
                        {t("companyAccounts.count", { count: rows.length })}
                      </p>
                      {rows.length === 0 ? (
                        <Empty
                          image={Empty.PRESENTED_IMAGE_SIMPLE}
                          description={t(
                            accounts.length
                              ? "companyAccounts.noResults"
                              : "companyAccounts.noCustomers",
                          )}
                        />
                      ) : (
                        rows.map((a) => (
                          <button
                            key={a.account_id}
                            type="button"
                            aria-pressed={selected === a.account_id}
                            className={`${styles.accountRow} ${
                              selected === a.account_id ? styles.selected : ""
                            }`}
                            onClick={() => setSelected(a.account_id)}
                          >
                            <span className={styles.rowHeading}>
                              <strong>{loginName(a)}</strong>
                              {badge(a)}
                              {operator && a.model_restoration_task && (
                                <Tag color="orange">
                                  {t(
                                    `companyAccounts.restoration_${a.model_restoration_task}`,
                                  )}
                                </Tag>
                              )}
                            </span>
                            <span className={styles.muted}>
                              {t("companyAccounts.seats", {
                                count: a.seat_count,
                              })}
                            </span>
                            <span className={styles.muted}>
                              {t("companyAccounts.expires", {
                                date: date(a.expires_at),
                              })}
                            </span>
                          </button>
                        ))
                      )}
                    </section>
                  )}
                  {(!operator || !mobile || account) && (
                    <section
                      className={styles.detail}
                      aria-label={t("companyAccounts.accountDetail")}
                    >
                      {!account ? (
                        <Empty
                          image={Empty.PRESENTED_IMAGE_SIMPLE}
                          description={t("companyAccounts.selectCustomer")}
                        />
                      ) : (
                        <>
                          {operator && mobile && (
                            <Button
                              icon={<ArrowLeft size={16} />}
                              onClick={() => setSelected(null)}
                              className={styles.back}
                            >
                              {t("companyAccounts.back")}
                            </Button>
                          )}
                          <div className={styles.detailHeading}>
                            <h2>{loginName(account)}</h2>
                            {badge(account)}
                          </div>
                          {operator && (
                            <CustomerUsage
                              key={account.account_id}
                              accountId={account.account_id}
                            />
                          )}
                          {operator && account.model_restoration_task && (
                            <Alert
                              type="warning"
                              showIcon
                              message={t(
                                `companyAccounts.restoration_${account.model_restoration_task}`,
                              )}
                              description={t("companyAccounts.restorationHint")}
                              action={
                                <Button onClick={() => setSection("models")}>
                                  {t("companyAccounts.openModelRestoration")}
                                </Button>
                              }
                            />
                          )}
                          <dl className={styles.facts}>
                            {account.activation_request &&
                              !account.activation_request.resolved_at && (
                                <div>
                                  <dt>
                                    {t("companyMembership.activationPending")}
                                  </dt>
                                  <dd>
                                    {
                                      account.activation_request
                                        .requested_by_username
                                    }{" "}
                                    ·{" "}
                                    {date(
                                      account.activation_request.requested_at,
                                    )}
                                  </dd>
                                </div>
                              )}
                            <div>
                              <dt>{t("companyAccounts.licenseType")}</dt>
                              <dd>
                                {t(
                                  account.license_type === "trial"
                                    ? "companyAccounts.trial"
                                    : "companyAccounts.licensed",
                                )}
                              </dd>
                            </div>
                            <div>
                              <dt>{t("companyAccounts.sharedExpiry")}</dt>
                              <dd>
                                {date(account.expires_at)}{" "}
                                <span className={styles.zone}>{zone}</span>
                              </dd>
                            </div>
                            <div>
                              <dt>{t("companyAccounts.ownerUsername")}</dt>
                              <dd>{loginName(account)}</dd>
                            </div>
                            <div>
                              <dt>{t("companyAccounts.seatUsage")}</dt>
                              <dd>
                                {t("companyAccounts.seats", {
                                  count: account.seat_count,
                                })}
                              </dd>
                            </div>
                          </dl>
                          {operator && (
                            <div className={styles.actions}>
                              <Button
                                type="primary"
                                disabled={busy}
                                onClick={() =>
                                  setOperation({ kind: "edit", account })
                                }
                              >
                                {t(
                                  account.license_type === "trial"
                                    ? "companyAccounts.activate"
                                    : "companyAccounts.editRenew",
                                )}
                              </Button>
                              <Popconfirm
                                title={t(
                                  account.enabled
                                    ? "companyAccounts.disableAccountConfirm"
                                    : "companyAccounts.enableAccountConfirm",
                                )}
                                onConfirm={() =>
                                  mutate(
                                    () =>
                                      companyAccountsApi.update(
                                        account.account_id,
                                        {
                                          expires_at: account.expires_at,
                                          enabled: !account.enabled,
                                        },
                                      ),
                                    true,
                                  )
                                }
                              >
                                <Button
                                  danger={Boolean(account.enabled)}
                                  disabled={busy}
                                >
                                  {t(
                                    account.enabled
                                      ? "companyAccounts.disableAccount"
                                      : "companyAccounts.enable",
                                  )}
                                </Button>
                              </Popconfirm>
                            </div>
                          )}
                          <Tabs
                            items={[
                              {
                                key: "members",
                                label: t("companyAccounts.members"),
                                children: (
                                  <>
                                    <div className={styles.sectionIntro}>
                                      <p className={styles.muted}>
                                        {t("companyAccounts.memberHint")}
                                      </p>
                                      {canManage && (
                                        <Button
                                          icon={<Plus size={16} />}
                                          disabled={!account.active || busy}
                                          onClick={() =>
                                            setOperation({
                                              kind: "member",
                                              account,
                                            })
                                          }
                                        >
                                          {t("companyAccounts.addMember")}
                                        </Button>
                                      )}
                                    </div>
                                    {account.members.map((m) => (
                                      <div
                                        key={m.member_id}
                                        className={styles.memberRow}
                                      >
                                        <div>
                                          <strong>
                                            {m.display_name || m.username}
                                          </strong>
                                          <div className={styles.memberMeta}>
                                            <span>{m.username}</span>
                                            <Typography.Text
                                              type="secondary"
                                              title={
                                                account.account_id +
                                                ":" +
                                                m.member_id
                                              }
                                              copyable={{
                                                text:
                                                  account.account_id +
                                                  ":" +
                                                  m.member_id,
                                              }}
                                            >
                                              {t("taxDesk.bindingId")}
                                            </Typography.Text>
                                            <Tag>
                                              {t(`companyAccounts.${m.kind}`)}
                                            </Tag>
                                            {!m.enabled && (
                                              <Tag>
                                                {t("companyAccounts.disabled")}
                                              </Tag>
                                            )}
                                          </div>
                                        </div>
                                        {memberActions(m)}
                                      </div>
                                    ))}
                                  </>
                                ),
                              },
                              ...(canManage
                                ? [
                                    {
                                      key: "devices",
                                      label: t("companyAccounts.devices"),
                                      children: (
                                        <>
                                          <div className={styles.sectionIntro}>
                                            <p className={styles.muted}>
                                              {t("companyAccounts.deviceHint")}
                                            </p>
                                            <Button
                                              onClick={() => void loadDevices()}
                                              disabled={deviceLoading}
                                            >
                                              {t("companyAccounts.refresh")}
                                            </Button>
                                          </div>
                                          {deviceError && (
                                            <Alert
                                              type="error"
                                              showIcon
                                              message={deviceError}
                                            />
                                          )}
                                          {deviceLoading ? (
                                            <div
                                              role="status"
                                              aria-label={t(
                                                "companyAccounts.loading",
                                              )}
                                              aria-busy="true"
                                            >
                                              {[0, 1].map((key) => (
                                                <div
                                                  key={key}
                                                  className={styles.skeletonRow}
                                                >
                                                  <Skeleton
                                                    active
                                                    title={{ width: "40%" }}
                                                    paragraph={{ rows: 3 }}
                                                  />
                                                </div>
                                              ))}
                                            </div>
                                          ) : devices.length === 0 ? (
                                            <Empty
                                              image={
                                                Empty.PRESENTED_IMAGE_SIMPLE
                                              }
                                              description={t(
                                                "companyAccounts.noDevices",
                                              )}
                                            />
                                          ) : (
                                            devices.map((d) => (
                                              <div
                                                key={d.session_id}
                                                className={styles.memberRow}
                                              >
                                                <div>
                                                  <strong>
                                                    {d.device_name}
                                                  </strong>
                                                  <p className={styles.muted}>
                                                    {d.username} ·{" "}
                                                    {t(
                                                      d.revoked_at
                                                        ? "companyAccounts.revoked"
                                                        : d.expires_at <=
                                                          Date.now() / 1000
                                                        ? "companyAccounts.expired"
                                                        : "companyAccounts.signedIn",
                                                    )}
                                                  </p>
                                                  <p className={styles.muted}>
                                                    {t(
                                                      "companyAccounts.lastSeen",
                                                      {
                                                        date: date(d.last_seen),
                                                      },
                                                    )}
                                                  </p>
                                                  <p className={styles.muted}>
                                                    {t(
                                                      "companyAccounts.sessionExpiry",
                                                      {
                                                        date: date(
                                                          d.expires_at,
                                                        ),
                                                      },
                                                    )}
                                                  </p>
                                                </div>
                                                {!d.revoked_at && (
                                                  <Popconfirm
                                                    title={t(
                                                      "companyAccounts.revokeConfirm",
                                                    )}
                                                    onConfirm={() =>
                                                      mutate(
                                                        () =>
                                                          companyAccountsApi.revoke(
                                                            account.account_id,
                                                            d.session_id,
                                                          ),
                                                        true,
                                                      )
                                                    }
                                                  >
                                                    <Button
                                                      danger
                                                      disabled={busy}
                                                    >
                                                      {t(
                                                        "companyAccounts.revoke",
                                                      )}
                                                    </Button>
                                                  </Popconfirm>
                                                )}
                                              </div>
                                            ))
                                          )}
                                        </>
                                      ),
                                    },
                                  ]
                                : []),
                            ]}
                          />
                        </>
                      )}
                    </section>
                  )}
                </div>
              )}
              <p className={styles.footer}>{t("companyAccounts.privacy")}</p>
            </>
          )}
        </main>
        {originReview && (
          <OriginVerification
            {...originReview}
            onClose={() => setOriginReview(null)}
            onSaved={async () => {
              setOriginReview(null);
              await load();
            }}
          />
        )}
        {operation && (
          <AccountForms
            operation={operation}
            zone={zone}
            onClose={() => setOperation(null)}
            onSaved={async (changed) => {
              setOperation(null);
              if (changed) {
                await signOut();
              } else {
                await load();
                await loadDevices();
              }
            }}
          />
        )}
      </div>
    </ConfigProvider>
  );
}
