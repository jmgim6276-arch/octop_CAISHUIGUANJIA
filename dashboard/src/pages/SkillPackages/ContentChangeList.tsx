import { Collapse } from "antd";
import { useTranslation } from "react-i18next";
import type { ContentItemChange } from "../../api/modules/contentUpdates";
import styles from "./ContentChanges.module.less";

const kinds = ["skill", "package", "expert"] as const;

/** The publisher preview and customer drawer use the same release comparison. */
export default function ContentChangeList({
  items,
}: {
  items: ContentItemChange[];
}) {
  const { t } = useTranslation();
  const packages = new Map(
    items
      .filter((item) => item.kind === "package")
      .map((item) => [item.id, item.name]),
  );
  const groups = kinds.flatMap((kind) => {
    const rows = items.filter((item) => item.kind === kind);
    if (!rows.length) return [];
    return [
      {
        key: kind,
        label: t(`contentUpdates.groups.${kind}`, { count: rows.length }),
        children: (
          <ul className={styles.list}>
            {rows.map((item) => {
              const parents = item.package_ids
                .map((id) => packages.get(id))
                .filter(Boolean);
              return (
                <li key={item.id}>
                  <div className={styles.title}>
                    <strong>{item.name}</strong>
                    <span className={styles.badge}>
                      {t(`contentUpdates.actions.${item.change}`)}
                    </span>
                  </div>
                  {parents.length > 0 && (
                    <div>
                      {t("contentUpdates.belongsTo", {
                        names: parents.join(t("contentUpdates.separator")),
                      })}
                    </div>
                  )}
                  {item.reasons.length > 0 && (
                    <div>
                      {item.reasons
                        .map((reason) => t(`contentUpdates.reasons.${reason}`))
                        .join(t("contentUpdates.separator"))}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        ),
      },
    ];
  });

  return groups.length ? (
    <Collapse
      size="small"
      className={styles.groups}
      items={groups}
      defaultActiveKey={items.length <= 8 ? [groups[0].key] : []}
    />
  ) : (
    <span className={styles.hint}>{t("contentUpdates.noItemChanges")}</span>
  );
}
