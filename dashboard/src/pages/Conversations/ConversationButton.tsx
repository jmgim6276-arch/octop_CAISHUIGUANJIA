import { ChevronRight, Pin } from "lucide-react";
import { useTranslation } from "react-i18next";
import type { Conversation } from "../../api/modules/conversations";
import type { OctopAgent } from "../../context/AgentContext";
import ExpertAgentAvatar from "../Chat/components/ExpertAgentAvatar";
import styles from "./index.module.less";

function localTime(timestamp: number, locale: string) {
  const date = new Date(timestamp * 1000);
  if (!timestamp || Number.isNaN(date.valueOf())) return null;
  const now = new Date();
  const day = (d: Date) => Date.UTC(d.getFullYear(), d.getMonth(), d.getDate());
  const days = (day(now) - day(date)) / 86400000;
  const label =
    days === 0
      ? date.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" })
      : days === 1
      ? new Intl.RelativeTimeFormat(locale, { numeric: "auto" }).format(
          -1,
          "day",
        )
      : days > 1 && days < 7
      ? date.toLocaleDateString(locale, { weekday: "short" })
      : date.toLocaleDateString(locale, {
          month: "numeric",
          day: "numeric",
          year:
            date.getFullYear() === now.getFullYear() ? undefined : "numeric",
        });
  return (
    <time dateTime={date.toISOString()} title={date.toLocaleString(locale)}>
      {label}
    </time>
  );
}

export default function ConversationButton({
  row,
  agent,
  onClick,
}: {
  row: Conversation;
  agent?: OctopAgent;
  onClick: () => void;
}) {
  const { t, i18n } = useTranslation();
  const customers = row.customer_names.join(" · ");
  return (
    <button type="button" className={styles.task} onClick={onClick}>
      <ExpertAgentAvatar
        iconName={agent?.icon_name}
        iconUrl={agent?.icon_url}
        color={agent?.color}
        size={35}
        iconSize={17}
        className={styles.avatar}
      />
      <span className={styles.details}>
        <b title={row.title || ""}>
          {row.pinned && <Pin size={13} aria-label={t("chat.pin")} />}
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
      {localTime(row.last_active, i18n.language)}
      <ChevronRight size={15} aria-hidden />
    </button>
  );
}
