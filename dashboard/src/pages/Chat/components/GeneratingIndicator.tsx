import { useTranslation } from "react-i18next";
import { useElapsedSince } from "../../../hooks/useElapsedSeconds";
import { useAgent } from "../../../context/AgentContext";
import { isTeamAgent, isTeamHostSpeaker } from "../../../utils/teamAgent";
import { rewritePeerSpeakerId } from "../../../utils/remoteExpert";
import { ExpertMessageAvatar } from "./MessageSender";
import styles from "../index.module.less";

import type { GenerationPhase } from "./generatingGate";

interface GeneratingIndicatorProps {
  phase?: GenerationPhase;
  /** Start of this stream, retained until the host finishes. */
  startedAt?: number | null;
  /**
   * Host turn already settled; only team members (or late peers) are still
   * producing — softer named copy.
   */
  membersOnly?: boolean;
  /** Named speakers still generating (e.g. ["临床助手"]). */
  speakerNames?: ReadonlyArray<string>;
  /** Expert whose reply has not drawn a row yet. Keeps the avatar from popping in later. */
  showAvatar?: boolean;
  agentId?: string | null;
}

/**
 * Bottom-left live status for the turn. Stop/cancel stays on the composer —
 * this row is status text only so it can remain visible the whole time.
 */
function GeneratingAvatar({ agentId }: { agentId?: string | null }) {
  const { t } = useTranslation();
  const { agents, activeAgent } = useAgent();
  const isTeamRoom = isTeamAgent(activeAgent);
  const speakerId =
    rewritePeerSpeakerId(activeAgent?.agent_id, agentId) ||
    agentId ||
    activeAgent?.agent_id;
  const hostSpeaker = isTeamHostSpeaker(
    isTeamRoom,
    speakerId,
    activeAgent?.agent_id,
  );
  const expert =
    (speakerId && agents.find((item) => item.agent_id === speakerId)) ||
    (!isTeamRoom || hostSpeaker ? activeAgent : undefined);
  const avatarProfileId = hostSpeaker
    ? activeAgent?.agent_id
    : speakerId || undefined;
  if (!expert && !avatarProfileId) return null;
  const avatarTooltip = hostSpeaker
    ? t("chat.teamHostHover", {
        name: activeAgent?.name || expert?.name || "",
      })
    : expert?.name || undefined;
  return (
    <div className={styles.avatarCol}>
      <ExpertMessageAvatar
        name={expert?.name || avatarProfileId}
        color={expert?.color}
        iconName={expert?.icon_name}
        iconUrl={expert?.icon_url}
        tooltip={avatarTooltip}
        profileAgentId={avatarProfileId}
      />
    </div>
  );
}

/** Keep clock ticks out of the live region so only stage changes are announced. */
function TurnClock({ startedAt }: { startedAt: number }) {
  const { t } = useTranslation();
  const elapsed = useElapsedSince(startedAt);
  return (
    <span
      className={styles.generatingTimer}
      role="timer"
      aria-label={t("chat.generationElapsed", { seconds: elapsed })}
    >
      {Math.floor(elapsed / 60)}:{String(elapsed % 60).padStart(2, "0")}
    </span>
  );
}

export default function GeneratingIndicator({
  phase,
  startedAt = null,
  membersOnly = false,
  speakerNames = [],
  showAvatar = false,
  agentId = null,
}: GeneratingIndicatorProps) {
  const { t } = useTranslation();
  const named = speakerNames.filter((n) => n.trim());
  let label: string;
  if (membersOnly || (!phase && named.length > 0)) {
    if (named.length === 1) {
      label = t("chat.memberResponding", {
        name: named[0],
        defaultValue: "{{name}} 正在回答",
      });
    } else if (named.length > 1) {
      label = t("chat.membersRespondingNamed", {
        names: named.join(t("chat.nameJoin", { defaultValue: "、" })),
        defaultValue: "{{names}} 正在回答",
      });
    } else {
      label = t("chat.membersResponding", {
        defaultValue: "成员回答中",
      });
    }
  } else if (phase) {
    const labels = {
      preparing: t("chat.stagePreparing", "正在准备回答"),
      thinking: t("chat.processThinkingLive", "深度思考中"),
      model: t("chat.stageModel", "正在整理回答"),
      tool: t("chat.stageTool", "正在执行工具"),
      file: t("chat.stageFile", "正在生成文件"),
      read: t("chat.stageRead", "正在读取文件"),
      task: t("chat.stageTask", "正在处理子任务"),
      approval: t("chat.stageApproval", "等待你确认"),
    };
    label = labels[phase];
  } else {
    label = t("chat.generating", "生成中");
  }

  return (
    <div className={styles.turnInset}>
      <div className={styles.generatingIndicator}>
        {showAvatar ? <GeneratingAvatar agentId={agentId} /> : null}
        <div className={styles.generatingStatus}>
          <span className={styles.thinkingDot} />
          <span className={styles.thinkingDot} />
          <span className={styles.thinkingDot} />
          <span role="status" className={styles.generatingText}>
            {label}
          </span>
          {!membersOnly && startedAt != null && startedAt > 0 ? (
            <TurnClock key={startedAt} startedAt={startedAt} />
          ) : null}
        </div>
      </div>
    </div>
  );
}
