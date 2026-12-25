import { memo } from "react";
import { Typography } from "antd";
import { useTranslation } from "react-i18next";

import type { ConnectorCatalogEntry } from "../../../api/modules/connectors";
import { ConnectorLogo, connectorAccent } from "./connectorDefs";
import styles from "./index.module.less";

interface ConnectorCardProps {
  entry: ConnectorCatalogEntry;
  configured?: boolean;
  onConfigure: (entry: ConnectorCatalogEntry, instance: null) => void;
}

export const ConnectorCard = memo(function ConnectorCard({
  entry,
  onConfigure,
  configured,
}: ConnectorCardProps) {
  const { t } = useTranslation();
  const accent = connectorAccent(entry);
  const disabled = entry.phase !== "available";
  const isPrivate = entry.mcp_mode === "private";

  return (
    <div
      className={`${styles.typeCard}${
        disabled ? ` ${styles.typeCardDisabled}` : ""
      }`}
      style={{ "--connector-accent": accent } as React.CSSProperties}
      onClick={() => !disabled && onConfigure(entry, null)}
      role="button"
      tabIndex={disabled ? -1 : 0}
      aria-disabled={disabled}
      onKeyDown={(e) => {
        if (!disabled && (e.key === "Enter" || e.key === " ")) {
          e.preventDefault();
          onConfigure(entry, null);
        }
      }}
    >
      <div className={styles.typeCardBody}>
        <div className={styles.typeCardHeader}>
          <div className={styles.typeCardIconLarge}>
            <ConnectorLogo kind={entry.kind} icon={entry.icon} size={40} />
          </div>
          <div className={styles.typeCardTitleCol}>
            <Typography.Text
              className={styles.typeCardTitle}
              ellipsis={{ tooltip: entry.name }}
            >
              {entry.name}
            </Typography.Text>
            <span
              className={styles.categoryChip}
              style={{ color: accent, background: `${accent}18` }}
            >
              {t(`connectors.category.${entry.category}`, entry.category)}
            </span>
          </div>
        </div>

        <div className={styles.typeCardDesc}>{entry.description}</div>
      </div>

      {!disabled ? (
        <div className={styles.typeCardFooter}>
          <span
            className={styles.connectionState}
            data-connected={!!configured}
          >
            {isPrivate && !configured
              ? t("connectors.unconfigured", "未配置")
              : t(
                  configured
                    ? "workbenchBar.configured"
                    : "workbenchBar.disconnected",
                )}
          </span>
          <div className={styles.typeCardHint}>
            {isPrivate
              ? t("connectors.privateCredentials", "配置个人凭据")
              : t(
                  configured ? "workbenchBar.add" : "connectors.clickToConnect",
                )}
          </div>
        </div>
      ) : (
        <div className={styles.typeCardFooterSpacer} aria-hidden />
      )}
    </div>
  );
});
