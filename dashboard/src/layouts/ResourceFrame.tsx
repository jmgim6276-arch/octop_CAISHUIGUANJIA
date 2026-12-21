import type { ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useCurrentUser } from "../hooks/useCurrentUser";
import { resourceLinks } from "./resourceLinks";
import styles from "./ResourceFrame.module.less";

export default function ResourceFrame({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const links = resourceLinks(useCurrentUser());
  return (
    <div className={styles.frame}>
      {links.length > 1 && (
        <nav className={styles.links} aria-label={t("nav.resources")}>
          {links.map((link) => (
            <NavLink key={link.path} to={link.path}>
              {t(link.label)}
            </NavLink>
          ))}
        </nav>
      )}
      <div className={styles.page}>{children}</div>
    </div>
  );
}
