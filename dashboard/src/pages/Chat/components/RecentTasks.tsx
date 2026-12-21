import { useState } from "react";
import { Alert, Button, Spin } from "antd";
import {
  ChevronRight,
  Cloud,
  MessageSquare,
  Pin,
  UsersRound,
} from "lucide-react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import type { TaskFilter } from "../../../api/modules/conversations";
import { useConversations } from "../../Conversations/useConversations";
import TaskTabs from "../../Conversations/TaskTabs";
import { useWorkbenchLabels } from "./workbenchLabels";
import styles from "./Workbench.module.less";

function localTime(timestamp: number, locale: string) {
  const date = new Date(timestamp * 1000);
  if (!timestamp || Number.isNaN(date.valueOf())) return "";
  const now = new Date();
  return now.toDateString() === date.toDateString()
    ? date.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" })
    : date.toLocaleDateString(locale, {
        month: "numeric",
        day: "numeric",
        year: date.getFullYear() === now.getFullYear() ? undefined : "numeric",
      });
}

export default function RecentTasks({
  customer,
  onOpen,
}: {
  customer: string | null;
  onOpen: (sessionId: string, agentId: string) => void;
}) {
  const labels = useWorkbenchLabels();
  const { t, i18n } = useTranslation();
  const [status, setStatus] = useState<TaskFilter>();
  const { rows, counts, loading, error, refresh, cloudFailed } =
    useConversations({
      customer: customer || undefined,
      status,
      limit: 5,
    });
  const params = new URLSearchParams();
  if (customer) params.set("customer", customer);
  if (status) params.set("status", status);
  return (
    <section
      className={styles.recent}
      aria-busy={loading}
      aria-label={labels.recent}
    >
      <header>
        <h2>{labels.recent}</h2>
        <TaskTabs
          recent
          counts={loading ? undefined : counts}
          status={status}
          onChange={setStatus}
        />
        <Link to={{ pathname: "/conversations", search: params.toString() }}>
          {labels.all}
          <ChevronRight size={15} aria-hidden />
        </Link>
      </header>
      {(error || cloudFailed) && (
        <Alert
          type="warning"
          message={t(
            error ? "conversations.loadFailed" : "conversations.cloudFailed",
          )}
          action={
            <Button size="small" onClick={refresh}>
              {t("common.retry")}
            </Button>
          }
        />
      )}
      {loading ? (
        <div className={styles.blank}>
          <Spin size="small" />
        </div>
      ) : !rows.length && !error && !cloudFailed ? (
        <p className={styles.blank}>{t("conversations.empty")}</p>
      ) : (
        rows.map((row) => {
          const Icon = row.pinned
            ? Pin
            : row.source === "cloud"
            ? Cloud
            : row.source === "team"
            ? UsersRound
            : MessageSquare;
          const customerLabel = row.customer_names.join("、");
          return (
            <button
              type="button"
              className={styles.row}
              key={row.agent_id + ":" + row.thread_id}
              onClick={() => onOpen(row.thread_id, row.agent_id)}
            >
              <Icon size={17} aria-hidden />
              <span>
                <strong title={row.title || undefined}>
                  {row.title || t("conversations.unnamed")}
                </strong>
                <small title={customerLabel || undefined}>
                  {customerLabel}
                  <span className={styles.inlineOwner}>
                    {customerLabel && " · "}
                    {row.agent_name}
                  </span>
                </small>
              </span>
              <span className={styles.owner} title={row.agent_name}>
                {row.agent_name}
              </span>
              <span className={styles.status} data-status={row.status}>
                {t("conversations." + row.status)}
              </span>
              <time>{localTime(row.last_active, i18n.language)}</time>
              <ChevronRight size={15} aria-hidden />
            </button>
          );
        })
      )}
    </section>
  );
}
