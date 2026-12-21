import { useTranslation } from "react-i18next";
import type { ContentChanges } from "../../api/modules/contentUpdates";
import type { SkillPackage } from "../../api/types/skillPackage";
import type { SkillSpec } from "../Agent/Skills/useSkills";
import styles from "./ContentChanges.module.less";

export function WorkspaceUpdateBadge({
  changes,
  skill,
}: {
  changes?: ContentChanges | null;
  skill: Pick<SkillSpec, "companySource" | "kind" | "slug">;
}) {
  const { t } = useTranslation();
  const source = skill.companySource;
  if (
    skill.kind !== "workspace" ||
    !source ||
    changes?.from_version !== source.version
  )
    return null;
  const item = changes.items.find(
    (row) =>
      row.kind === "skill" &&
      row.id === source.id &&
      row.ui_id === skill.slug &&
      row.change !== "added",
  );
  if (!item) return null;
  return (
    <span className={styles.badge}>
      {t(
        item.change === "removed"
          ? "contentUpdates.sourceRemoved"
          : "contentUpdates.sourceUpdated",
      )}
    </span>
  );
}

export default function ContentUpdateBadge({
  changes,
  pack,
  skillSlug,
}: {
  changes?: ContentChanges | null;
  pack: SkillPackage;
  skillSlug?: string;
}) {
  const { t } = useTranslation();
  if (!changes || pack.created_by !== "company-content") return null;
  // A newly added skill can reuse the local slug of a removed one.
  const item = changes.items.find(
    (row) =>
      row.change !== "added" &&
      row.kind === (skillSlug ? "skill" : "package") &&
      row.ui_id === (skillSlug ?? pack.id),
  );
  if (!item) return null;
  return (
    <span className={styles.badge}>
      {t(
        item.change === "removed"
          ? "contentUpdates.willRemove"
          : "contentUpdates.hasUpdate",
      )}
    </span>
  );
}
