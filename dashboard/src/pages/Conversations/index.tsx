import {
  Alert,
  Button,
  Dropdown,
  Empty,
  Input,
  Modal,
  Select,
  Spin,
  Tag,
} from "antd";
import {
  Archive,
  ChevronRight,
  Ellipsis,
  GitFork,
  Pencil,
  Pin,
  PinOff,
  Plus,
  Search,
  Trash2,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useSearchParams } from "react-router-dom";
import type { Conversation } from "../../api/modules/conversations";
import { customersApi } from "../../api/modules/customers";
import { octopThreadsApi } from "../../api/modules/octopThreads";
import { useAgent } from "../../context/AgentContext";
import { modal } from "../../utils/antdModal";
import { message } from "../../utils/antdMessage";
import ExpertAgentAvatar from "../Chat/components/ExpertAgentAvatar";
import { removeSession } from "../Chat/hooks/chatStore";
import {
  confirmDeleteConversation,
  deleteConversation,
} from "../Chat/utils/deleteConversation";
import TaskTabs from "./TaskTabs";
import { useConversations } from "./useConversations";
import styles from "./index.module.less";

const PAGE_SIZE = 20;
function parseFilters(params: URLSearchParams) {
  const status = params.get("status");
  const source = params.get("source");
  return {
    status:
      status === "pending" || status === "running" || status === "completed"
        ? status
        : undefined,
    source:
      source === "expert" || source === "team" || source === "cloud"
        ? source
        : undefined,
    agent: params.get("agent") || undefined,
    customer: params.get("customer") || undefined,
    q: params.get("q") || undefined,
  } as const;
}

export default function Conversations() {
  const { t, i18n } = useTranslation();
  const { agents } = useAgent();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const filters = parseFilters(params);
  const [search, setSearch] = useState(filters.q || "");
  const [extra, setExtra] = useState({ key: "", size: 0 });
  const limit = PAGE_SIZE + (extra.key === params.toString() ? extra.size : 0);
  const { rows, counts, loading, total, error, refresh, cloudFailed } =
    useConversations({ ...filters, limit });
  const [editing, setEditing] = useState<Conversation>();
  const [title, setTitle] = useState("");
  const [saving, setSaving] = useState(false);
  const byAgent = useMemo(
    () => new Map(agents.map((a) => [a.agent_id, a])),
    [agents],
  );
  const formatter = useMemo(
    () =>
      new Intl.DateTimeFormat(i18n.language, {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      }),
    [i18n.language],
  );
  const selectedAgent = filters.agent ? byAgent.get(filters.agent) : undefined;
  const customerName =
    filters.customer &&
    rows[0]?.customer_names[rows[0].customer_ids.indexOf(filters.customer)];

  function update(key: string, value?: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next);
  }
  useEffect(() => {
    setSearch(filters.q || "");
  }, [filters.q]);
  useEffect(() => {
    const q = search.trim();
    if (q === (filters.q || "")) return;
    const timer = window.setTimeout(() => {
      const next = new URLSearchParams(params);
      if (q) next.set("q", q);
      else next.delete("q");
      setParams(next, { replace: true });
    }, 240);
    return () => window.clearTimeout(timer);
  }, [params, filters.q, search, setParams]);

  function open(agentId: string, threadId: string) {
    void octopThreadsApi.rebind(agentId, threadId).catch(() => {});
    navigate(
      `/chat/${encodeURIComponent(agentId)}/${encodeURIComponent(threadId)}`,
    );
  }
  async function save() {
    if (!editing || !title.trim() || saving) return;
    setSaving(true);
    try {
      await octopThreadsApi.rename(
        editing.agent_id,
        editing.thread_id,
        title.trim(),
      );
      setEditing(undefined);
      refresh();
    } catch {
      message.error(t("common.saveFailed"));
    } finally {
      setSaving(false);
    }
  }
  async function act(key: string, row: Conversation) {
    const { agent_id: aid, thread_id: tid } = row;
    try {
      if (key === "pin") {
        await octopThreadsApi.patch(aid, tid, { pinned: !row.pinned });
        refresh();
      } else if (key === "rename") {
        setTitle(row.title || "");
        setEditing(row);
      } else if (key === "fork") {
        const branch = await octopThreadsApi.fork(aid, tid, {
          assistant_turns_from_end: 1,
        });
        open(aid, branch.thread_id);
      } else if (key === "archive") {
        modal.confirm({
          title: t("customers.importHistory"),
          content: (
            <>
              <b>{row.title || t("conversations.unnamed")}</b>
              <p>{t("customers.historyHelp")}</p>
            </>
          ),
          okText: t("customers.startImport"),
          onOk: async () => {
            try {
              await customersApi.importHistory([tid]);
              navigate("/customers?view=jobs");
            } catch {
              message.error(t("common.saveFailed"));
            }
          },
        });
      } else if (key === "delete") {
        confirmDeleteConversation(t, async (compact) => {
          if (await deleteConversation(aid, tid, compact, t)) {
            removeSession(tid);
            refresh();
          }
        });
      }
    } catch {
      message.error(
        t(key === "fork" ? "chat.forkFailed" : "common.saveFailed"),
      );
    }
  }
  return (
    <main className={styles.page}>
      <div className={styles.content}>
        <header>
          <h1>{t("conversations.title")}</h1>
          {filters.customer && (
            <Button
              type="primary"
              icon={<Plus size={16} />}
              onClick={() =>
                navigate(
                  `/chat${
                    selectedAgent
                      ? "/" + encodeURIComponent(selectedAgent.agent_id)
                      : ""
                  }?customer=${encodeURIComponent(filters.customer!)}`,
                )
              }
            >
              {t("conversations.new")}
            </Button>
          )}
        </header>
        <TaskTabs
          status={filters.status}
          counts={loading ? undefined : counts}
          onChange={(value) => update("status", value)}
        />
        <div className={styles.toolbar}>
          <h2>{t("conversations.records")}</h2>
          <Input
            allowClear
            maxLength={160}
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            prefix={<Search size={16} aria-hidden />}
            placeholder={t("conversations.search")}
            aria-label={t("conversations.search")}
          />
          <Select
            value={filters.source || "sources"}
            aria-label={t("conversations.source")}
            onChange={(value) =>
              update("source", value === "sources" ? undefined : value)
            }
            options={["sources", "expert", "team", "cloud"].map((value) => ({
              value,
              label: t("conversations." + value),
            }))}
          />
        </div>
        {(filters.agent || filters.customer) && (
          <div className={styles.filters}>
            {filters.agent && (
              <Tag
                closable
                onClose={(event) => {
                  event.preventDefault();
                  update("agent");
                }}
              >
                {selectedAgent?.name || filters.agent}
              </Tag>
            )}
            {filters.customer && (
              <Tag
                closable
                onClose={(event) => {
                  event.preventDefault();
                  update("customer");
                }}
              >
                {customerName || t("conversations.customer")}
              </Tag>
            )}
          </div>
        )}
        {(error || cloudFailed) && (
          <Alert
            showIcon
            type="warning"
            message={t(
              error ? "conversations.loadFailed" : "conversations.cloudFailed",
            )}
            action={
              <Button size="small" onClick={refresh}>
                {t("common.refresh")}
              </Button>
            }
          />
        )}
        <div aria-busy={loading}>
          {loading && (
            <div className={styles.center}>
              <Spin />
            </div>
          )}
          {!loading && !error && !rows.length && (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={t("conversations.empty")}
            >
              {params.toString() && (
                <Button onClick={() => setParams({})}>
                  {t("conversations.removeFilter")}
                </Button>
              )}
            </Empty>
          )}
          {rows.map((row) => {
            const a = byAgent.get(row.agent_id);
            const busy = row.status === "pending" || row.status === "running";
            const when = new Date(row.last_active * 1000);
            const customers = row.customer_names.join(" · ");
            return (
              <div
                className={styles.row}
                key={row.agent_id + ":" + row.thread_id}
              >
                <button
                  type="button"
                  className={styles.task}
                  onClick={() => open(row.agent_id, row.thread_id)}
                >
                  <ExpertAgentAvatar
                    iconName={a?.icon_name}
                    iconUrl={a?.icon_url}
                    color={a?.color}
                    size={36}
                  />
                  <span className={styles.details}>
                    <b title={row.title || ""}>
                      {row.pinned && (
                        <Pin size={13} aria-label={t("chat.pin")} />
                      )}
                      {row.title || t("conversations.unnamed")}
                    </b>
                    {customers && <small title={customers}>{customers}</small>}
                  </span>
                  <span className={styles.owner} title={row.agent_name}>
                    {row.agent_name}
                  </span>
                  <span className={styles.pill} data-status={row.status}>
                    {t("conversations." + row.status)}
                  </span>
                  <time dateTime={when.toISOString()}>
                    {formatter.format(when)}
                  </time>
                  <ChevronRight size={16} aria-hidden />
                </button>
                {row.source !== "cloud" && (
                  <Dropdown
                    trigger={["click"]}
                    placement="bottomRight"
                    menu={{
                      items: [
                        {
                          key: "pin",
                          label: t(row.pinned ? "chat.unpin" : "chat.pin"),
                          icon: row.pinned ? (
                            <PinOff size={15} />
                          ) : (
                            <Pin size={15} />
                          ),
                        },
                        {
                          key: "rename",
                          label: t("common.rename"),
                          icon: <Pencil size={15} />,
                        },
                        {
                          key: "fork",
                          label: t("conversations.fork"),
                          icon: <GitFork size={15} />,
                          disabled: busy,
                          title: busy ? t("conversations.busy") : undefined,
                        },
                        {
                          key: "archive",
                          label: t("customers.importHistory"),
                          icon: <Archive size={15} />,
                          disabled: busy || row.channel_type !== "dashboard",
                          title: busy ? t("conversations.busy") : undefined,
                        },
                        {
                          key: "delete",
                          label: t("common.delete"),
                          icon: <Trash2 size={15} />,
                          disabled: busy,
                          title: busy ? t("conversations.busy") : undefined,
                          danger: true,
                        },
                      ],
                      onClick: ({ key }) => void act(key, row),
                    }}
                  >
                    <Button
                      type="text"
                      aria-label={t("conversations.menu")}
                      title={t("conversations.menu")}
                      icon={<Ellipsis size={17} />}
                    />
                  </Dropdown>
                )}
              </div>
            );
          })}
        </div>
        {rows.length < total && (
          <div className={styles.center}>
            <Button
              onClick={() => setExtra({ key: params.toString(), size: limit })}
            >
              {t("conversations.more")}
            </Button>
          </div>
        )}
        <Modal
          open={!!editing}
          title={t("common.rename")}
          onCancel={() => setEditing(undefined)}
          okText={t("common.save")}
          okButtonProps={{ disabled: !title.trim() }}
          confirmLoading={saving}
          onOk={() => void save()}
        >
          <Input
            maxLength={200}
            value={title}
            aria-label={t("common.rename")}
            onChange={(e) => setTitle(e.target.value)}
            onPressEnter={() => void save()}
          />
        </Modal>
      </div>
    </main>
  );
}
