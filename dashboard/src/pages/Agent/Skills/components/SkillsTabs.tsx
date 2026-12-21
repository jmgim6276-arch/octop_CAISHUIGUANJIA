/**
 * SkillsTabs — the full skills surface:
 *   1. Customized Skills  (workspace kind, editable + deletable)
 *   2. Built-in Skills    (builtin kind, toggle only)
 *   3. Skill Packages     (when permitted)
 *   4. Skill Market       (SkillHub marketplace)
 *
 * Extracted from the Skills page so it can be embedded both on the dedicated
 * `/skills` route and inside drawers (e.g. the expert skill catalog). It takes
 * an explicit `agentId` so callers decide which agent's skills to show.
 */

import { useLayoutEffect, useMemo, useState } from "react";
import { Empty } from "antd";
import { Blocks, Package, Sparkles, Store } from "lucide-react";
import { useTranslation } from "react-i18next";
import TabBar, {
  type TabBarItem,
} from "../../../../components/TabLabel/TabBar";
import InstalledSkillsTab from "./InstalledSkillsTab";
import SkillPackagesTab from "./SkillPackagesTab";
import SkillHubTab from "./SkillHubTab";
import ContentUpdateDrawer from "../../../SkillPackages/ContentUpdateDrawer";
import type { ContentChanges } from "../../../../api/modules/contentUpdates";
import { useSkills } from "../useSkills";
import styles from "../index.module.less";
import { useCurrentUser } from "../../../../hooks/useCurrentUser";
import { userCanAny, PERM } from "../../../../utils/permissions";

type SkillsTab = "custom" | "builtin" | "skillhub" | "packages";

const SKILL_TABS: TabBarItem<SkillsTab>[] = [
  { key: "custom", labelKey: "skills.customizedSkills", icon: Sparkles },
  { key: "builtin", labelKey: "skills.builtinSkills", icon: Blocks },
  { key: "packages", labelKey: "skills.skillPackages", icon: Package },
  { key: "skillhub", labelKey: "skills.tencentSkillHub", icon: Store },
];

interface SkillsTabsProps {
  /** Agent whose skills are shown. */
  agentId: string | null;
  showBuiltins?: boolean;
  library?: boolean;
}

export default function SkillsTabs({
  agentId,
  showBuiltins,
  library,
}: SkillsTabsProps) {
  const { t } = useTranslation();
  const currentUser = useCurrentUser();
  // Hide the skill-packages tab for users without the `skill_packages` permission.
  const canSkillPackages = userCanAny(currentUser, PERM.skillPackages);
  const remoteAgent = Boolean(agentId?.startsWith("bridge:"));
  const [activeTab, setActiveTab] = useState<SkillsTab>("custom");
  const [changes, setChanges] = useState<ContentChanges | null>(null);
  const [revision, setRevision] = useState(0);
  const tabs = useMemo(
    () =>
      SKILL_TABS.filter(
        (tab) => tab.key !== "packages" || (canSkillPackages && !remoteAgent),
      ).map((tab) =>
        library && tab.key === "packages"
          ? { ...tab, labelKey: "resources.assigned" }
          : tab,
      ),
    [canSkillPackages, remoteAgent, library],
  );
  // Personalization keeps inactive tabs mounted. Honor a link from Tools even on a return visit.
  useLayoutEffect(() => {
    if (showBuiltins) setActiveTab("builtin");
  }, [showBuiltins]);
  const resolvedTab =
    activeTab === "packages" && (!canSkillPackages || remoteAgent)
      ? "custom"
      : activeTab;
  const onInstalledTab =
    resolvedTab === "custom" ||
    resolvedTab === "builtin" ||
    resolvedTab === "packages";
  const installedSkills = useSkills(agentId, { enabled: onInstalledTab });

  const noAgent = (
    <Empty
      description={t("skills.noAgentSelected")}
      style={{ marginTop: 64 }}
    />
  );

  return (
    <div className={styles.skillsTabs}>
      <div className={styles.skillsNav}>
        <TabBar tabs={tabs} activeKey={resolvedTab} onChange={setActiveTab} />
        {currentUser?.company_auth_mode === "client" &&
          canSkillPackages &&
          !remoteAgent && (
            <ContentUpdateDrawer
              onChanges={setChanges}
              onInstalled={() => {
                if (onInstalledTab) void installedSkills.fetchSkills();
                setRevision((value) => value + 1);
              }}
            />
          )}
      </div>

      <div className={styles.skillsTabsContent}>
        {resolvedTab === "custom" || resolvedTab === "builtin" ? (
          agentId ? (
            <InstalledSkillsTab
              key={agentId}
              agentId={agentId}
              kind={resolvedTab === "builtin" ? "builtin" : "custom"}
              {...installedSkills}
              changes={canSkillPackages && !remoteAgent ? changes : null}
            />
          ) : (
            noAgent
          )
        ) : resolvedTab === "skillhub" && agentId ? (
          <SkillHubTab key={agentId} target={{ type: "agent", agentId }} />
        ) : resolvedTab === "packages" && agentId && canSkillPackages ? (
          <SkillPackagesTab
            key={`${agentId}-${revision}`}
            changes={changes}
            agentId={agentId}
            skills={installedSkills.skills}
            fetchSkills={installedSkills.fetchSkills}
            toggleEnabled={installedSkills.toggleEnabled}
          />
        ) : (
          noAgent
        )}
      </div>
    </div>
  );
}
