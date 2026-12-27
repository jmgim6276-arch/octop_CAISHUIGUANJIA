import { useState } from "react";
import { Alert, Button, Spin } from "antd";
import { ChevronRight } from "lucide-react";
import type { OctopAgent } from "../../../context/AgentContext";
import ConversationButton from "../../Conversations/ConversationButton";
import rowsStyles from "../../Conversations/index.module.less";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import type { TaskFilter } from "../../../api/modules/conversations";
import { useConversations } from "../../Conversations/useConversations";
import TaskTabs from "../../Conversations/TaskTabs";
import { useWorkbenchLabels } from "./workbenchLabels";
import styles from "./Workbench.module.less";

export default function RecentTasks({
  agents = [],
  customer,
  onOpen,
}: {
  agents?: OctopAgent[];
  customer: string | null;
  onOpen: (sessionId: string, agentId: string) => void;
}) {
  const labels = useWorkbenchLabels();
  const { t } = useTranslation();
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
        rows.map((row) => (
          <div
            className={rowsStyles.row}
            key={row.agent_id + ":" + row.thread_id}
          >
            <ConversationButton
              row={row}
              agent={agents.find((agent) => agent.agent_id === row.agent_id)}
              onClick={() => onOpen(row.thread_id, row.agent_id)}
            />
          </div>
        ))
      )}
    </section>
  );
}
