import {
  Calculator,
  ChartNoAxesCombined,
  FileCheck,
  ShieldCheck,
} from "lucide-react";
import type { OctopAgent } from "../../../context/AgentContext";
import { useTranslation } from "react-i18next";
import styles from "./Workbench.module.less";

const tasks = [
  {
    title: "经营分析报告",
    en: "Operating report",
    experts: ["财务总监", "财务经营分析专家", "经营分析专家"],
    icon: ChartNoAxesCombined,
  },
  {
    title: "税务风险自查",
    en: "Tax risk review",
    experts: ["税务风险自查专家", "税务风控专家"],
    icon: ShieldCheck,
  },
  {
    title: "合同涉税审查",
    en: "Contract tax review",
    experts: ["合同涉税审查专家", "合同审查专家"],
    icon: FileCheck,
  },
  {
    title: "凭证核对",
    en: "Check vouchers",
    experts: ["会计准则专家", "财务会计专家"],
    icon: Calculator,
  },
];

export function WorkbenchShortcuts({
  agents,
  current,
  onChoose,
}: {
  agents: OctopAgent[];
  current: OctopAgent;
  onChoose: (agentId: string, text: string) => void;
}) {
  const { i18n, t } = useTranslation();
  return (
    <div
      className={styles.suggestions}
      role="group"
      aria-label={t("toolSettings.tasks.title")}
    >
      {tasks.map(({ title, en, experts, icon: Icon }) => {
        // Names are suggestions only. Resolve a unique eligible local target
        // before switching. A missing or ambiguous match keeps the editor's scope.
        const matches = agents.filter(
          (a) =>
            a.kind !== "team" &&
            !a.bridge &&
            !a.is_shared &&
            a.is_owner !== false &&
            a.state === "running" &&
            experts.includes(a.name.trim()),
        );
        const target = matches.length === 1 ? matches[0] : current;
        const label = i18n.language.startsWith("zh") ? title : en;
        return (
          <button
            type="button"
            key={title}
            title={target.name}
            onClick={() => onChoose(target.agent_id, label)}
          >
            <Icon size={16} aria-hidden />
            <span>{label}</span>
          </button>
        );
      })}
    </div>
  );
}
