import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import {
  Alert,
  Button,
  ConfigProvider,
  Descriptions,
  Drawer,
  Empty,
  Form,
  Input,
  Modal,
  Popconfirm,
  Select,
  Space,
  Spin,
  Switch,
  Table,
  Tabs,
  Tag,
} from "antd";
import { ArrowLeft, Plus, RefreshCw, Settings, History } from "lucide-react";
import { useTranslation } from "react-i18next";
import {
  customersApi,
  type Customer,
  type ArchiveItem,
  type Followup,
  type ArchiveJob,
  type TrashRow,
  type HistoryCandidate,
  type ArchiveSettings,
} from "../../api/modules/customers";
import { providerApi } from "../../api/modules/provider";
import { request } from "../../api/request";
import { useServerTimezone } from "../../hooks/useServerTimezone";
import { message } from "../../utils/antdMessage";
import PageShell from "../../layouts/PageShell";
import SourceList from "./SourceList";
import { currentChatModel } from "./selection";
import { isBridgeAgentId } from "../../utils/remoteExpert";
import { useTheme } from "../../context/ThemeContext";
import styles from "./index.module.less";

type Expert = { id?: string; agent_id: string; name: string };
export default function CustomersPage() {
  const { t } = useTranslation();
  const { isDark, palette } = useTheme();
  const accessibleTheme = {
    token: {
      colorTextPlaceholder: isDark ? "#AEB3BF" : "#626976",
      colorError: isDark ? "#FFA6A3" : "#B42336",
      colorErrorHover: isDark ? "#FFCECB" : "#932037",
      colorErrorActive: isDark ? "#FFA6A3" : "#7A1B2E",
      ...(palette === "rose" && !isDark
        ? {
            colorPrimary: "#B83A50",
            colorPrimaryHover: "#9F2D43",
            colorPrimaryActive: "#8B263B",
            colorLink: "#B83A50",
            colorLinkHover: "#9F2D43",
            colorLinkActive: "#8B263B",
          }
        : {}),
    },
    components: {
      Button: {
        primaryColor: isDark && palette === "rose" ? "#1A1C28" : "#FFFFFF",
      },
    },
  };
  const navigate = useNavigate();
  const { customerId } = useParams();
  const [params, setParams] = useSearchParams();
  const zone = useServerTimezone();
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [inbox, setInbox] = useState<ArchiveItem[]>([]);
  const [sources, setSources] = useState<ArchiveItem[]>([]);
  const [followups, setFollowups] = useState<Followup[]>([]);
  const [jobs, setJobs] = useState<ArchiveJob[]>([]);
  const [trash, setTrash] = useState<TrashRow[]>([]);
  const [settings, setSettings] = useState<ArchiveSettings>({
    model_ref: "",
    paused: false,
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [tag, setTag] = useState<string>();
  const [editor, setEditor] = useState<Partial<Customer> | null>(null);
  const [saving, setSaving] = useState(false);
  const [assignment, setAssignment] = useState<ArchiveItem | null>(null);
  const [assignedIds, setAssignedIds] = useState<string[]>([]);
  const [excerpts, setExcerpts] = useState<Record<string, string>>({});
  const [followEditor, setFollowEditor] = useState<Partial<Followup> | null>(
    null,
  );
  const [history, setHistory] = useState<HistoryCandidate[] | null>(null);
  const [selectedHistory, setSelectedHistory] = useState<React.Key[]>([]);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [models, setModels] = useState<{ value: string; label: string }[]>([]);
  const [experts, setExperts] = useState<Expert[]>([]);
  const [mergeTarget, setMergeTarget] = useState<string>();
  const [mergeOpen, setMergeOpen] = useState(false);
  const [customerForm] = Form.useForm();
  const [followForm] = Form.useForm();
  const selected = customers.find((c) => c.id === customerId);
  useEffect(() => {
    const id = params.get("item");
    if (id && sources.length)
      document
        .getElementById(`source-${id}`)
        ?.scrollIntoView({ block: "center" });
  }, [params, sources]);
  const mainTab = params.get("view") || "customers";
  const detailTab = params.get("tab") || "overview";
  const fmt = (value: number) =>
    new Intl.DateTimeFormat(undefined, {
      timeZone: zone,
      year: "numeric",
      month: "short",
      day: "numeric",
    }).format(new Date(value * 1000));
  const today = new Intl.DateTimeFormat("en-CA", {
    timeZone: zone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
  const due = followups.filter(
    (f) => f.status === "pending" && f.due_date && f.due_date <= today,
  );
  const customerName = (id: string) =>
    customers.find((c) => c.id === id)?.name || id;
  const load = useCallback(async () => {
    try {
      const [c, i, f, j, r, s] = await Promise.all([
        customersApi.list(),
        customersApi.inbox(),
        customersApi.followups(),
        customersApi.jobs(),
        customersApi.trash(),
        customersApi.settings(currentChatModel()),
      ]);
      setCustomers(c);
      setInbox(i);
      setFollowups(f);
      setJobs(j);
      setTrash(r);
      setSettings(s);
      if (customerId) setSources(await customersApi.items(customerId));
      setError("");
    } catch (e) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  }, [customerId]);
  useEffect(() => {
    void load();
    const id = window.setInterval(() => void load(), 10000);
    return () => window.clearInterval(id);
  }, [load]);
  useEffect(() => {
    if (customerId)
      void request<Expert[]>("/agents")
        .then(setExperts)
        .catch(() => {});
  }, [customerId]);
  useEffect(() => {
    if (editor) {
      customerForm.resetFields();
      customerForm.setFieldsValue({
        kind: "unknown",
        aliases: [],
        tags: [],
        ...editor,
      });
    }
  }, [editor, customerForm]);
  useEffect(() => {
    if (followEditor) {
      followForm.resetFields();
      followForm.setFieldsValue(followEditor);
    }
  }, [followEditor, followForm]);
  const act = async (operation: () => Promise<unknown>) => {
    try {
      setSaving(true);
      await operation();
      await load();
    } catch (e) {
      message.error(String(e));
    } finally {
      setSaving(false);
    }
  };
  const assign = async (row: ArchiveItem) => {
    try {
      const original = await customersApi.original(row.id);
      setAssignment(original);
      setAssignedIds(original.associations.map((a) => a.customer_id));
      setExcerpts(
        Object.fromEntries(
          original.associations.map((a) => [a.customer_id, a.excerpt]),
        ),
      );
    } catch (e) {
      message.error(String(e));
    }
  };
  const filtered = useMemo(
    () =>
      customers.filter(
        (c) =>
          (!tag || c.tags.includes(tag)) &&
          `${c.name} ${c.aliases.join(" ")} ${c.tax_id} ${c.contact}`
            .toLowerCase()
            .includes(query.toLowerCase()),
      ),
    [customers, query, tag],
  );
  const sourceRows = sources.filter(
    (r) =>
      (detailTab === "conversation"
        ? r.kind === "message"
        : r.kind !== "message") &&
      `${r.filename} ${r.text}`.toLowerCase().includes(query.toLowerCase()),
  );
  const renderFollowups = (rows: Followup[]) =>
    rows.length ? (
      <div>
        {rows.map((f) => (
          <article className={styles.followup} key={f.id}>
            <div>
              <strong className={styles.followupTitle}>{f.title}</strong>
              <Space wrap>
                <Tag>{t(`customers.states.${f.status}`)}</Tag>
                <span>{customerName(f.customer_id)}</span>
                {f.due_date && (
                  <Tag
                    color={
                      f.status === "pending" && f.due_date < today
                        ? "error"
                        : undefined
                    }
                  >
                    {f.due_date}
                  </Tag>
                )}
              </Space>
            </div>
            <Space wrap>
              {f.status === "suggested" ? (
                <Button
                  size="small"
                  onClick={() => setFollowEditor({ ...f, status: "pending" })}
                >
                  {t("customers.confirmFollowup")}
                </Button>
              ) : (
                <Button
                  size="small"
                  onClick={() =>
                    void act(() =>
                      customersApi.editFollowup(f.id, {
                        title: f.title,
                        status:
                          f.status === "completed" ? "pending" : "completed",
                      }),
                    )
                  }
                >
                  {t(
                    f.status === "completed"
                      ? "customers.reopen"
                      : "customers.complete",
                  )}
                </Button>
              )}
              <Button size="small" onClick={() => setFollowEditor(f)}>
                {t("customers.edit")}
              </Button>
              <Popconfirm
                title={t("customers.recycleConfirm")}
                onConfirm={() =>
                  act(() => customersApi.recycle("followups", f.id))
                }
              >
                <Button size="small" danger>
                  {t("customers.recycle")}
                </Button>
              </Popconfirm>
            </Space>
          </article>
        ))}
      </div>
    ) : (
      <Empty description={t("customers.noFollowups")} />
    );

  const renderList = () => (
    <>
      <div className={styles.toolbar}>
        <Input.Search
          className={styles.search}
          aria-label={t("customers.search")}
          placeholder={t("customers.search")}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          allowClear
        />
        <Select
          className={styles.tags}
          aria-label={t("customers.filterTag")}
          placeholder={t("customers.filterTag")}
          allowClear
          value={tag}
          onChange={setTag}
          options={[...new Set(customers.flatMap((c) => c.tags))].map(
            (value) => ({ value, label: value }),
          )}
        />
      </div>
      {!filtered.length ? (
        <Empty
          description={t(
            customers.length ? "customers.noMatches" : "customers.empty",
          )}
        >
          <Button type="primary" onClick={() => setEditor({})}>
            {t("customers.create")}
          </Button>
        </Empty>
      ) : (
        <div className={styles.list}>
          {filtered.map((c) => (
            <article className={styles.customerRow} key={c.id}>
              <div>
                <Button
                  type="link"
                  className={styles.customerName}
                  onClick={() => navigate(`/customers/${c.id}`)}
                >
                  {c.name}
                </Button>
                <div className={styles.customerMeta}>
                  <span>
                    {t(`customers.kinds.${c.kind}`, {
                      defaultValue: t("customers.kinds.unknown"),
                    })}
                  </span>
                  {c.industry && <span>{c.industry}</span>}
                  {c.tags.map((x) => (
                    <Tag key={x}>{x}</Tag>
                  ))}
                </div>
                <div className={styles.customerMeta}>
                  <span>
                    {t("customers.materialCount", { count: c.material_count })}
                  </span>
                  <span>
                    {t("customers.pendingCount", { count: c.pending_count })}
                  </span>
                  <span>
                    {t("customers.lastContact")}: {fmt(c.last_contact)}
                  </span>
                </div>
              </div>
              <Button onClick={() => navigate(`/customers/${c.id}`)}>
                {t("customers.openRecord")}
              </Button>
            </article>
          ))}
        </div>
      )}
    </>
  );
  const overview = selected && (
    <div className={styles.overview}>
      <Descriptions
        column={1}
        size="small"
        items={[
          {
            key: "type",
            label: t("customers.type"),
            children: t(`customers.kinds.${selected.kind}`),
          },
          {
            key: "tax",
            label: t("customers.taxId"),
            children: selected.tax_id || t("customers.notRecorded"),
          },
          {
            key: "contact",
            label: t("customers.contact"),
            children: selected.contact || t("customers.notRecorded"),
          },
          {
            key: "industry",
            label: t("customers.industry"),
            children: selected.industry || t("customers.notRecorded"),
          },
        ]}
      />
      <section className={styles.section}>
        <h3>{t("customers.aiSummary")}</h3>
        <p className={styles.note}>
          {selected.summary || t("customers.summaryEmpty")}
        </p>
        {selected.summary_updated_at && (
          <p className={styles.muted}>
            {t("customers.updatedAt")}: {fmt(selected.summary_updated_at)}
          </p>
        )}
        {selected.summary_sources?.length > 0 && (
          <Space wrap>
            {selected.summary_sources.map((id, index) => (
              <Button
                size="small"
                key={id}
                onClick={() =>
                  setParams({
                    tab:
                      sources.find((s) => s.id === id)?.kind === "message"
                        ? "conversation"
                        : "materials",
                    item: id,
                  })
                }
              >
                {t("customers.sourceNumber", { number: index + 1 })}
              </Button>
            ))}
          </Space>
        )}
      </section>
      <section className={styles.section}>
        <h3>{t("customers.personalNotes")}</h3>
        <p className={styles.note}>
          {selected.notes || t("customers.notesEmpty")}
        </p>
        <Button onClick={() => setEditor(selected)}>
          {t("customers.editNotes")}
        </Button>
      </section>
      <section className={styles.section}>
        <h3>{t("customers.continueWithExpert")}</h3>
        <Select
          aria-label={t("customers.chooseExpert")}
          showSearch
          optionFilterProp="label"
          placeholder={t("customers.chooseExpert")}
          style={{ width: "100%" }}
          value={undefined}
          options={experts
            .filter((a) => !isBridgeAgentId(a.agent_id || a.id))
            .map((a) => ({
              value: a.agent_id || a.id,
              label: a.name,
            }))}
          onChange={(aid) => navigate(`/chat/${aid}?customer=${selected.id}`)}
        />
      </section>
    </div>
  );
  const detail = selected && (
    <>
      <div className={styles.toolbar}>
        <Button
          icon={<ArrowLeft size={16} />}
          onClick={() => {
            setQuery("");
            navigate("/customers");
          }}
        >
          {t("customers.back")}
        </Button>
        <Button
          onClick={() =>
            navigate(`/tax-desk?tab=reports&customer=${selected.id}`)
          }
        >
          {t("taxDesk.reports")}
        </Button>
        <Button
          onClick={() =>
            navigate(`/tax-desk?tab=opportunities&customer=${selected.id}`)
          }
        >
          {t("taxDesk.opportunities")}
        </Button>
        <Button onClick={() => setEditor(selected)}>
          {t("customers.edit")}
        </Button>
        <Button onClick={() => setMergeOpen(true)}>
          {t("customers.merge")}
        </Button>
        <Popconfirm
          title={t("customers.deleteCustomerConfirm")}
          onConfirm={() =>
            act(async () => {
              await customersApi.remove(selected.id);
              navigate("/customers");
            })
          }
        >
          <Button danger>{t("customers.recycle")}</Button>
        </Popconfirm>
      </div>
      <Tabs
        activeKey={detailTab}
        onChange={(key) => {
          setQuery("");
          setParams({ tab: key });
        }}
        items={[
          {
            key: "overview",
            label: t("customers.overview"),
            children: overview,
          },
          ...["materials", "conversation"].map((key) => ({
            key,
            label: t(`customers.${key}`),
            children: (
              <>
                <Input.Search
                  className={styles.search}
                  aria-label={t("customers.searchSources")}
                  placeholder={t("customers.searchSources")}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  allowClear
                />
                <SourceList
                  rows={sourceRows}
                  customerId={selected.id}
                  onAssign={(row) => void assign(row)}
                  onRefresh={() => void load()}
                />
              </>
            ),
          })),
          {
            key: "followups",
            label: t("customers.followups"),
            children: (
              <>
                <Button
                  icon={<Plus size={15} />}
                  onClick={() =>
                    setFollowEditor({
                      customer_id: selected.id,
                      title: "",
                      due_date: "",
                      status: "pending",
                    })
                  }
                >
                  {t("customers.addFollowup")}
                </Button>
                {renderFollowups(
                  followups.filter((f) => f.customer_id === selected.id),
                )}
              </>
            ),
          },
        ]}
      />
    </>
  );
  return (
    <ConfigProvider theme={accessibleTheme}>
      <PageShell
        stackActionsOnMobile
        title={selected?.name || t("customers.title")}
        subtitle={t("customers.subtitle")}
        actions={
          <div className={styles.actions}>
            <Button
              aria-label={t("customers.refresh")}
              icon={<RefreshCw size={16} />}
              onClick={() => void load()}
            />
            <Button
              icon={<History size={16} />}
              onClick={() =>
                void act(async () => {
                  setHistory(await customersApi.history());
                  setSelectedHistory([]);
                })
              }
            >
              {t("customers.importHistory")}
            </Button>
            <Button
              aria-label={t("customers.settings")}
              icon={<Settings size={16} />}
              onClick={() => {
                setSettingsOpen(true);
                void providerApi
                  .listResolvedModels()
                  .then((r) =>
                    setModels(
                      r.map((m) => ({
                        value: `${m.provider_name}/${m.model}`,
                        label: `${m.provider_name} · ${m.name || m.model}`,
                      })),
                    ),
                  )
                  .catch(() => {});
              }}
            />
            {!customerId && (
              <Button
                type="primary"
                icon={<Plus size={16} />}
                onClick={() => setEditor({})}
              >
                {t("customers.create")}
              </Button>
            )}
          </div>
        }
      >
        {error && (
          <Alert
            type="error"
            message={t("customers.loadFailed")}
            description={error}
            action={
              <Button onClick={() => void load()}>
                {t("customers.retry")}
              </Button>
            }
            showIcon
            style={{ marginBottom: 16 }}
          />
        )}
        {due.length > 0 && !customerId && (
          <Alert
            type="warning"
            message={t("customers.dueNotice", { count: due.length })}
            action={
              <Button
                size="small"
                onClick={() => setParams({ view: "followups" })}
              >
                {t("customers.viewFollowups")}
              </Button>
            }
            showIcon
            style={{ marginBottom: 16 }}
          />
        )}
        {loading ? (
          <Spin />
        ) : customerId ? (
          selected ? (
            detail
          ) : (
            !error && <Empty description={t("customers.notFound")} />
          )
        ) : (
          <Tabs
            activeKey={mainTab}
            onChange={(key) => setParams({ view: key })}
            items={[
              {
                key: "customers",
                label: t("customers.allCustomers"),
                children: renderList(),
              },
              {
                key: "inbox",
                label: `${t("customers.inbox")} (${inbox.length})`,
                children: (
                  <SourceList
                    rows={inbox}
                    onAssign={(row) => void assign(row)}
                    onRefresh={() => void load()}
                  />
                ),
              },
              {
                key: "followups",
                label: t("customers.followups"),
                children: renderFollowups(followups),
              },
              {
                key: "jobs",
                label: t("customers.processing"),
                children: jobs.length ? (
                  <div>
                    {jobs.map((j) => (
                      <article key={j.id} className={styles.followup}>
                        <div>
                          <strong>
                            {t(
                              j.kind === "history"
                                ? "customers.historyTask"
                                : "customers.analysisTask",
                            )}
                          </strong>
                          <p>
                            <Tag>
                              {t(`customers.states.${j.state}`, {
                                defaultValue: j.state,
                              })}
                            </Tag>
                            {j.thread_ids &&
                              `${j.done?.length || 0} / ${j.thread_ids.length}`}
                          </p>
                          {j.error && (
                            <p>
                              {t(`customers.errors.${j.error}`, {
                                defaultValue: t("customers.analysisFailed"),
                              })}
                            </p>
                          )}
                          {j.failures?.map((f) => (
                            <p key={f.thread_id}>
                              {f.thread_id}: {t("customers.historyUnavailable")}
                            </p>
                          ))}
                        </div>
                        <Button
                          onClick={() =>
                            void act(() =>
                              customersApi.jobAction(
                                j.id,
                                j.state === "pending" ||
                                  j.state === "processing"
                                  ? "pause"
                                  : j.state === "paused"
                                  ? "resume"
                                  : "retry",
                              ),
                            )
                          }
                        >
                          {t(
                            j.state === "pending" || j.state === "processing"
                              ? "customers.pause"
                              : j.state === "paused"
                              ? "customers.resume"
                              : "customers.retry",
                          )}
                        </Button>
                      </article>
                    ))}
                  </div>
                ) : (
                  <Empty description={t("customers.noJobs")} />
                ),
              },
              {
                key: "trash",
                label: t("customers.trash"),
                children: (
                  <>
                    <p className={styles.muted}>
                      {t("customers.trashDescription")}
                    </p>
                    {trash.length ? (
                      trash.map((r) => (
                        <article key={r.id} className={styles.followup}>
                          <div>
                            <strong>
                              {r.name ||
                                r.filename ||
                                r.title ||
                                t("customers.association")}
                            </strong>
                            <p className={styles.muted}>
                              {t("customers.deletedAt")}: {fmt(r.deleted_at)}
                            </p>
                          </div>
                          <Button
                            onClick={() =>
                              void act(() =>
                                customersApi.restore(r.resource, r.id),
                              )
                            }
                          >
                            {t("customers.restore")}
                          </Button>
                        </article>
                      ))
                    ) : (
                      <Empty description={t("customers.trashEmpty")} />
                    )}
                  </>
                ),
              },
            ]}
          />
        )}
        <Drawer
          title={t(editor?.id ? "customers.edit" : "customers.create")}
          open={editor !== null}
          onClose={() => setEditor(null)}
          width={520}
          extra={
            <Button
              type="primary"
              loading={saving}
              onClick={() =>
                void customerForm.validateFields().then((values) =>
                  act(async () => {
                    await customersApi.save(values, editor?.id);
                    setEditor(null);
                  }),
                )
              }
            >
              {t("customers.save")}
            </Button>
          }
        >
          <Form layout="vertical" form={customerForm}>
            <Form.Item
              name="name"
              label={t("customers.name")}
              rules={[{ required: true, whitespace: true }]}
            >
              <Input maxLength={200} />
            </Form.Item>
            <Form.Item name="kind" label={t("customers.type")}>
              <Select
                options={["enterprise", "person", "unknown"].map((value) => ({
                  value,
                  label: t(`customers.kinds.${value}`),
                }))}
              />
            </Form.Item>
            <Form.Item name="aliases" label={t("customers.aliases")}>
              <Select mode="tags" tokenSeparators={[",", "，"]} />
            </Form.Item>
            <Form.Item name="tax_id" label={t("customers.taxId")}>
              <Input />
            </Form.Item>
            <Form.Item name="industry" label={t("customers.industry")}>
              <Input />
            </Form.Item>
            <Form.Item name="contact" label={t("customers.contact")}>
              <Input />
            </Form.Item>
            <Form.Item name="tags" label={t("customers.tags")}>
              <Select mode="tags" tokenSeparators={[",", "，"]} />
            </Form.Item>
            <Form.Item name="notes" label={t("customers.personalNotes")}>
              <Input.TextArea rows={5} />
            </Form.Item>
          </Form>
        </Drawer>
        <Drawer
          title={t("customers.assign")}
          open={!!assignment}
          onClose={() => setAssignment(null)}
          width={600}
          extra={
            <Button
              type="primary"
              loading={saving}
              onClick={() =>
                assignment &&
                void act(async () => {
                  await customersApi.assign(
                    assignment.id,
                    assignedIds.map((id) => ({
                      customer_id: id,
                      excerpt: excerpts[id] || "",
                    })),
                  );
                  setAssignment(null);
                })
              }
            >
              {t("customers.confirmAssignment")}
            </Button>
          }
        >
          <p className={styles.muted}>{t("customers.assignmentHelp")}</p>
          <pre className={styles.assignmentSource}>
            {assignment?.text || assignment?.filename}
          </pre>
          <Select
            mode="multiple"
            aria-label={t("customers.selectCustomers")}
            placeholder={t("customers.selectCustomers")}
            style={{ width: "100%" }}
            value={assignedIds}
            options={customers.map((c) => ({ value: c.id, label: c.name }))}
            onChange={setAssignedIds}
          />
          {assignment?.kind === "message" &&
            assignedIds.map((id) => (
              <Form.Item
                key={id}
                label={customerName(id)}
                style={{ marginTop: 20 }}
              >
                <Input.TextArea
                  rows={4}
                  value={excerpts[id] || ""}
                  placeholder={t("customers.verbatimExcerpt")}
                  onChange={(e) =>
                    setExcerpts({ ...excerpts, [id]: e.target.value })
                  }
                />
              </Form.Item>
            ))}
          <Button style={{ marginTop: 16 }} onClick={() => setEditor({})}>
            {t("customers.create")}
          </Button>
        </Drawer>
        <Drawer
          title={t("customers.followup")}
          open={followEditor !== null}
          onClose={() => setFollowEditor(null)}
          width={480}
          extra={
            <Button
              type="primary"
              loading={saving}
              onClick={() =>
                void followForm.validateFields().then((values) =>
                  act(async () => {
                    if (followEditor?.id)
                      await customersApi.editFollowup(followEditor.id, values);
                    else
                      await customersApi.addFollowup(
                        followEditor?.customer_id || "",
                        values,
                      );
                    setFollowEditor(null);
                  }),
                )
              }
            >
              {t("customers.save")}
            </Button>
          }
        >
          <Form form={followForm} layout="vertical">
            <Form.Item
              name="title"
              label={t("customers.followupTitle")}
              rules={[{ required: true, whitespace: true }]}
            >
              <Input.TextArea rows={3} />
            </Form.Item>
            <Form.Item name="due_date" label={t("customers.dueDate")}>
              <Input type="date" />
            </Form.Item>
            <Form.Item name="status" label={t("customers.status")}>
              <Select
                options={["suggested", "pending", "completed"].map((value) => ({
                  value,
                  label: t(`customers.states.${value}`),
                }))}
              />
            </Form.Item>
          </Form>
        </Drawer>
        <Drawer
          title={t("customers.settings")}
          open={settingsOpen}
          onClose={() => setSettingsOpen(false)}
          width={480}
          extra={
            <Button
              type="primary"
              loading={saving}
              onClick={() =>
                void act(async () => {
                  await customersApi.setSettings(settings);
                  setSettingsOpen(false);
                })
              }
            >
              {t("customers.save")}
            </Button>
          }
        >
          <p>{t("customers.settingsHelp")}</p>
          <Form layout="vertical">
            <Form.Item label={t("customers.analysisModel")}>
              <Select
                allowClear
                showSearch
                optionFilterProp="label"
                style={{ width: "100%" }}
                value={settings.model_ref || undefined}
                options={models}
                onChange={(value) =>
                  setSettings({ ...settings, model_ref: value || "" })
                }
              />
            </Form.Item>
            <Form.Item label={t("customers.pauseAnalysis")}>
              <Switch
                checked={settings.paused}
                onChange={(paused) => setSettings({ ...settings, paused })}
              />
            </Form.Item>
          </Form>
          <p className={styles.muted}>{t("customers.analysisScope")}</p>
        </Drawer>
        <Modal
          title={t("customers.importHistory")}
          open={history !== null}
          onCancel={() => setHistory(null)}
          width={800}
          confirmLoading={saving}
          okText={t("customers.startImport")}
          okButtonProps={{ disabled: !selectedHistory.length }}
          onOk={() =>
            void act(async () => {
              await customersApi.importHistory(selectedHistory.map(String));
              setHistory(null);
              setParams({ view: "jobs" });
            })
          }
        >
          <p>{t("customers.historyHelp")}</p>
          <Table<HistoryCandidate>
            size="small"
            rowKey="thread_id"
            dataSource={history || []}
            pagination={{ pageSize: 8 }}
            scroll={{ x: 550 }}
            rowSelection={{
              selectedRowKeys: selectedHistory,
              onChange: setSelectedHistory,
            }}
            columns={[
              { title: t("customers.conversation"), dataIndex: "title" },
              { title: t("customers.expert"), dataIndex: "agent_name" },
              {
                title: t("customers.timeRange"),
                render: (_, r) =>
                  `${fmt(r.created_at)} — ${fmt(r.last_active)}`,
              },
              {
                title: t("customers.attachments"),
                render: (_, r) =>
                  r.attachment_count ?? t("customers.countAfterRead"),
              },
            ]}
          />
        </Modal>
        <Modal
          title={t("customers.merge")}
          open={mergeOpen}
          onCancel={() => setMergeOpen(false)}
          okText={t("customers.confirmMerge")}
          okButtonProps={{ disabled: !mergeTarget }}
          onOk={() =>
            selected &&
            mergeTarget &&
            void act(async () => {
              await customersApi.merge(selected.id, mergeTarget);
              setMergeOpen(false);
              navigate(`/customers/${mergeTarget}`);
            })
          }
        >
          <p>{t("customers.mergeHelp")}</p>
          <Select
            style={{ width: "100%" }}
            value={mergeTarget}
            onChange={setMergeTarget}
            options={customers
              .filter((c) => c.id !== customerId)
              .map((c) => ({ value: c.id, label: c.name }))}
          />
        </Modal>
      </PageShell>
    </ConfigProvider>
  );
}
