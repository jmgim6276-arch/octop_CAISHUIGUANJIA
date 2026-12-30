import { Empty } from "antd";
import { useTranslation } from "react-i18next";
import { useLocation } from "react-router-dom";
import { useAgent } from "../../context/AgentContext";
import { useIsMobile } from "../../hooks/useIsMobile";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import PageShell from "../../layouts/PageShell";
import { isTeamAgent } from "../../utils/teamAgent";
import TaskTools from "./Tools/TaskTools";
import SkillsTabs from "./Skills/components/SkillsTabs";

export default function ResourceLibrary() {
  const { t } = useTranslation();
  const { activeAgent, activeAgentId } = useAgent();
  const user = useCurrentUser();
  const mobile = useIsMobile();
  const { pathname, state } = useLocation();
  const tools = pathname === "/tool-access";
  return (
    <PageShell
      title={t(tools ? "resources.tools" : "nav.skills")}
      subtitle={tools ? undefined : t("resources.skillNote")}
      agentScoped
      fill={!mobile && !tools}
    >
      {isTeamAgent(activeAgent) ? (
        <Empty
          description={t("agentSelector.teamNeedsExpert", {
            name: activeAgent?.name ?? "",
          })}
        />
      ) : tools ? (
        <TaskTools
          key={[user?.id, activeAgentId].join(":")}
          agentId={activeAgentId}
        />
      ) : (
        <SkillsTabs
          key={activeAgentId}
          agentId={activeAgentId}
          showBuiltins={state?.showBuiltinSkills === true}
          library
        />
      )}
    </PageShell>
  );
}
