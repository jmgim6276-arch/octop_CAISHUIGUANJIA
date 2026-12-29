import type { ReactNode } from "react";
import { NavLink, useLocation, useSearchParams } from "react-router-dom";
import { BookOpen, Package, Plug, Sparkles, Wrench } from "lucide-react";
import { Button } from "antd";
import { useTranslation } from "react-i18next";
import { useCurrentUser } from "../hooks/useCurrentUser";
import { resourceLinks } from "./resourceLinks";
import styles from "./ResourceFrame.module.less";

export default function ResourceFrame({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const links = resourceLinks(useCurrentUser());
  const { pathname } = useLocation();
  const [params, setParams] = useSearchParams();
  const managing = params.get("manage") === "1";
  const icons: Record<string, typeof Plug> = {
    "/skill-library": Sparkles,
    "/skill-packages": Package,
    "/knowledge-bases": BookOpen,
    "/connectors": Plug,
    "/tool-access": Wrench,
  };
  const isConnector = pathname === "/connectors";
  return (
    <div className={styles.frame}>
      <div className={styles.title}>
        <h1>{t("nav.resources")}</h1>
        {isConnector && (
          <Button
            onClick={() => {
              const next = new URLSearchParams(params);
              if (managing) next.delete("manage");
              else next.set("manage", "1");
              setParams(next);
            }}
          >
            {t(managing ? "workbenchBar.browse" : "workbenchBar.manage")}
          </Button>
        )}
      </div>
      {links.length > 1 && (
        <nav className={styles.links} aria-label={t("nav.resources")}>
          {links.map((link) => {
            const Icon = icons[link.path];
            return (
              <NavLink key={link.path} to={link.path}>
                {Icon && <Icon size={15} strokeWidth={1.7} />}
                {t(link.label)}
              </NavLink>
            );
          })}
        </nav>
      )}
      <div className={styles.page}>{children}</div>
    </div>
  );
}
