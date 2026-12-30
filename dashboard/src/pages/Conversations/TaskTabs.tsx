import {
  CheckCircle2,
  Clock3,
  LoaderCircle,
  MessagesSquare,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import type { TaskFilter, TaskCounts } from "../../api/modules/conversations";
import styles from "./index.module.less";
const items = [
  ["all", MessagesSquare],
  ["pending", Clock3],
  ["running", LoaderCircle],
  ["completed", CheckCircle2],
] as const;

interface Props {
  status?: TaskFilter;
  onChange: (status: TaskFilter | undefined) => void;
  counts?: TaskCounts;
  recent?: boolean;
}

export default function TaskTabs({ status, onChange, counts, recent }: Props) {
  const { t } = useTranslation();
  return (
    <div
      role="group"
      aria-label={t("conversations.status")}
      className={recent ? styles.quick : styles.tabs}
    >
      {items.map(([key, Icon]) => (
        <button
          key={key}
          type="button"
          aria-pressed={(status || "all") === key}
          onClick={() => onChange(key === "all" ? undefined : key)}
        >
          {!recent && <Icon size={16} aria-hidden />}
          {t("conversations." + key)}
          {counts && <small>{counts[key]}</small>}
        </button>
      ))}
    </div>
  );
}
