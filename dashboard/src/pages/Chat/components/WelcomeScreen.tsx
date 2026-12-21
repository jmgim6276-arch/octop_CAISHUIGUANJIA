import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { FileText, UsersRound } from "lucide-react";
import { BRAND } from "../../../config/brand";
import type { OctopAgent } from "../../../context/AgentContext";
import { withExpertMention } from "../utils/expertMention";
import ExpertAgentAvatar from "./ExpertAgentAvatar";
import { ExpertIcon } from "../../Experts/components/iconForName";
import { useWorkbenchLabels } from "./workbenchLabels";
import styles from "./Workbench.module.less";

export interface WelcomeQuickCard {
  title: string;
  description: string;
  prompt: string;
  color: string;
  icon_name?: string | null;
  icon_url?: string | null;
  expertName?: string;
}

interface WelcomeScreenProps {
  agent: OctopAgent | null;
  customerName?: string | null;
  welcomeSuffix?: string | null;
  isTeam?: boolean;
}

export default function WelcomeScreen({
  agent,
  customerName,
  welcomeSuffix,
  isTeam,
}: WelcomeScreenProps) {
  const { t } = useTranslation();
  const labels = useWorkbenchLabels();
  const title = customerName
    ? labels.forCustomer(customerName)
    : agent?.name?.trim() || labels.title;
  const description =
    welcomeSuffix ||
    (isTeam ? t("chatWelcome.descriptionWithTeamSuffix") : null);
  return (
    <header className={styles.welcome}>
      <h1>
        {!customerName && !agent && (
          <img
            src={BRAND.icon}
            width={34}
            height={34}
            alt={BRAND.companyName}
            draggable={false}
          />
        )}
        {!customerName &&
          agent?.name &&
          (isTeam ? (
            <UsersRound size={25} aria-hidden />
          ) : (
            <ExpertAgentAvatar
              iconName={agent.icon_name}
              iconUrl={agent.icon_url}
              color={agent.color}
              size={34}
              iconSize={20}
            />
          ))}
        <span>{title}</span>
      </h1>
      {description && <p>{description}</p>}
    </header>
  );
}

export function ExpertShortcuts({
  cards,
  onChoose,
  canManageTeam,
  compact,
}: {
  cards: WelcomeQuickCard[];
  onChoose: (text: string) => void;
  canManageTeam: boolean;
  compact: boolean;
}) {
  const labels = useWorkbenchLabels();
  const { t } = useTranslation();
  const visible = cards.filter(
    (card) => card.title.trim() && card.prompt.trim(),
  );
  if (!visible.length && !canManageTeam) return null;
  const list = (
    <div className={styles.suggestions}>
      {canManageTeam && (
        <Link to="/experts?tab=teams">
          <UsersRound size={17} aria-hidden />
          {labels.team}
        </Link>
      )}
      {visible.map((card, index) => (
        <button
          type="button"
          key={index}
          title={card.description}
          onClick={() =>
            onChoose(
              card.expertName
                ? withExpertMention(card.prompt, card.expertName)
                : card.prompt,
            )
          }
        >
          {card.icon_name || card.icon_url ? (
            <ExpertIcon
              iconUrl={card.icon_url}
              iconName={card.icon_name}
              size={17}
            />
          ) : (
            <FileText size={17} aria-hidden />
          )}
          <span>
            {card.title}
            {card.expertName && <small>@{card.expertName}</small>}
          </span>
        </button>
      ))}
    </div>
  );
  return compact ? (
    <details className={styles.expertTasks}>
      <summary>{labels.expertTasks}</summary>
      {list}
    </details>
  ) : (
    <section aria-label={t("chatWelcome.promptSectionTitle")}>{list}</section>
  );
}
