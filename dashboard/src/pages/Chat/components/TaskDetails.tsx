import { useState } from "react";
import { Button, Drawer } from "antd";
import { ListChecks, Paperclip } from "lucide-react";
import { useTranslation } from "react-i18next";
import type { TaskStatus } from "../../../api/modules/conversations";
import type { ChatMessage } from "../hooks/useChat";
import UserMessageComposerTags, {
  hasUserComposerTags,
  type ComposerTagLookups,
} from "./UserMessageComposerTags";
import TurnDeliverables, { groupDeliverables } from "./TurnDeliverables";
import { useWorkbenchLabels } from "./workbenchLabels";
import styles from "./Workbench.module.less";

interface Props {
  messages: ChatMessage[];
  lookups: ComposerTagLookups;
  agentName?: string | null;
  isTeam: boolean;
  customerName?: string | null;
  pending: boolean;
  running: boolean;
  mobile: boolean;
}

export function turnStatus(
  last: ChatMessage | undefined,
  pending: boolean,
  running: boolean,
): TaskStatus {
  if (pending) return "pending";
  if (running) return "running";
  if (last?.taskInterrupted || last?.status === "error" || last?.errorInfo)
    return "interrupted";
  return last?.role === "assistant" &&
    last.status !== "streaming" &&
    last.content.trim()
    ? "completed"
    : "idle";
}

function TaskInfo({
  messages,
  lookups,
  agentName,
  isTeam,
  customerName,
  pending,
  running,
}: Props) {
  const labels = useWorkbenchLabels();
  const { t } = useTranslation();
  const status = turnStatus(messages.at(-1), pending, running);
  // Keep this scoped to the last user request; files and references attached
  // to older turns can belong to a different customer.
  let start = messages.length - 1;
  while (start >= 0 && messages[start].role !== "user") start--;
  const request = messages[start];
  const turn = start < 0 ? [] : messages.slice(start);
  const attachments = request?.attachments ?? [];
  const references = request?.composerContext;
  return (
    <div className={styles.details}>
      <dl>
        <dt>{t("conversations.status")}</dt>
        <dd>
          <span className={styles.status} data-status={status}>
            {t("conversations." + status)}
          </span>
        </dd>
        {agentName && (
          <>
            <dt>{isTeam ? labels.currentTeam : labels.currentExpert}</dt>
            <dd>{agentName}</dd>
          </>
        )}
        {customerName && (
          <>
            <dt>{t("customers.currentCustomer")}</dt>
            <dd>{customerName}</dd>
          </>
        )}
      </dl>
      <h3>{labels.references}</h3>
      {hasUserComposerTags(references) && (
        <UserMessageComposerTags context={references} lookups={lookups} />
      )}
      {attachments.length > 0 && (
        <ul>
          {attachments.map((a, i) => (
            <li key={i}>
              <Paperclip size={15} aria-hidden />
              {a.filename || a.kind}
            </li>
          ))}
        </ul>
      )}
      {!hasUserComposerTags(references) && !attachments.length && (
        <p>{labels.noReferences}</p>
      )}
      <h3>{labels.outputs}</h3>
      {groupDeliverables(turn).length ? (
        <TurnDeliverables messages={turn} />
      ) : (
        <p>{labels.noOutputs}</p>
      )}
    </div>
  );
}

export default function TaskDetails(props: Props) {
  const [open, setOpen] = useState(false);
  const labels = useWorkbenchLabels();
  return (
    <>
      <Button
        type="text"
        className={styles.detailsToggle}
        aria-label={labels.details}
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen(true)}
        icon={<ListChecks size={17} aria-hidden />}
      >
        {props.mobile ? null : labels.details}
      </Button>
      <Drawer
        title={labels.details}
        open={open}
        width="min(380px,100vw)"
        placement="right"
        onClose={() => setOpen(false)}
        destroyOnHidden
      >
        {open && <TaskInfo {...props} />}
      </Drawer>
    </>
  );
}
