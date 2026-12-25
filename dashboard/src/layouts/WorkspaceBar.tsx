import { useEffect, useMemo, useState } from "react";
import { Input, Modal, Spin } from "antd";
import {
  MessagesSquare,
  PanelLeft,
  Search,
  Sparkles,
  Wrench,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import { useLocation, useNavigate } from "react-router-dom";
import AvatarDropdown from "../components/AvatarDropdown";
import { useCurrentUser, useSetCurrentUser } from "../hooks/useCurrentUser";
import { useServerCapabilities } from "../hooks/useServerCapabilities";
import { useConversations } from "../pages/Conversations/useConversations";
import {
  DESKTOP_DRAG_REGION_CLASS,
  DESKTOP_NO_DRAG_CLASS,
} from "../utils/desktopChrome";
import { buildNavSections, type NavItem } from "./sidebarNav";
import { resourceLinks, resourceShortcuts } from "./resourceLinks";
import s from "./WorkspaceBar.module.less";

function SearchPanel({
  items,
  close,
}: {
  items: NavItem[];
  close: () => void;
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(input.trim()), 200);
    return () => window.clearTimeout(timer);
  }, [input]);
  const result = useConversations({ q: query || undefined, limit: 6 });
  const go = (path: string) => {
    close();
    navigate(path);
  };
  const pages = items.filter((item) =>
    t(item.labelKey).toLowerCase().includes(input.trim().toLowerCase()),
  );
  return (
    <Modal
      open
      onCancel={close}
      title={t("workbenchBar.search")}
      footer={null}
      width={600}
      destroyOnHidden
    >
      <Input
        size="large"
        prefix={<Search size={16} />}
        allowClear
        autoFocus
        aria-label={t("workbenchBar.searchHint")}
        placeholder={t("workbenchBar.searchHint")}
        value={input}
        onChange={(e) => setInput(e.target.value)}
        onPressEnter={(e) => {
          if (!e.nativeEvent.isComposing)
            go("/conversations?q=" + encodeURIComponent(input.trim()));
        }}
      />
      <div className={s.results}>
        <strong>{t("conversations.title")}</strong>
        {result.loading || input.trim() !== query ? (
          <Spin size="small" />
        ) : result.error ? (
          <p>{t("workbenchBar.failed")}</p>
        ) : result.rows.length ? (
          result.rows.map((row) => (
            <button
              type="button"
              key={row.agent_id + ":" + row.thread_id}
              onClick={() =>
                go(
                  "/chat/" +
                    encodeURIComponent(row.agent_id) +
                    "/" +
                    encodeURIComponent(row.thread_id),
                )
              }
            >
              <MessagesSquare size={15} />
              <span>{row.title || row.agent_name}</span>
              <small>{row.agent_name}</small>
            </button>
          ))
        ) : (
          <p>{t("workbenchBar.empty")}</p>
        )}
        {pages.length > 0 && (
          <>
            <strong>{t("workbenchBar.pages")}</strong>
            <div className={s.pages}>
              {pages.map((item) => (
                <button
                  type="button"
                  key={item.key}
                  onClick={() => go(item.path)}
                >
                  {item.icon}
                  {t(item.labelKey)}
                </button>
              ))}
            </div>
          </>
        )}
      </div>
    </Modal>
  );
}

export default function WorkspaceBar({
  selectedKey,
  isMobile,
  onToggle,
}: {
  selectedKey: string;
  isMobile: boolean;
  onToggle: () => void;
}) {
  const { t } = useTranslation();
  const user = useCurrentUser();
  const setUser = useSetCurrentUser();
  const { mobileEnabled } = useServerCapabilities();
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  const items = useMemo(() => {
    const entries = buildNavSections(user, { mobileEnabled })
      .flatMap((group) => group.items)
      .filter((i) => i.key !== "resources");
    for (const link of resourceLinks(user))
      if (!entries.some((i) => i.path === link.path))
        entries.push({
          key: link.path,
          path: link.path,
          labelKey: link.label,
          icon:
            link.path === "/skill-library" ? (
              <Sparkles size={16} />
            ) : (
              <Wrench size={16} />
            ),
        });
    return entries;
  }, [user, mobileEnabled]);
  useEffect(() => {
    setOpen(false);
  }, [pathname, user?.id]);
  useEffect(() => {
    const shortcut = (event: KeyboardEvent) => {
      if (
        event.defaultPrevented ||
        event.isComposing ||
        event.altKey ||
        event.shiftKey ||
        !(event.ctrlKey || event.metaKey) ||
        event.key.toLowerCase() !== "k"
      )
        return;
      if (document.querySelector('[role="dialog"][aria-modal="true"]') && !open)
        return;
      event.preventDefault();
      setOpen(true);
    };
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, [open]);
  const key =
    resourceShortcuts.has(selectedKey) || selectedKey === "resources"
      ? "nav.resources"
      : items.find((i) => i.key === selectedKey)?.labelKey;
  return (
    <header className={s.top + " " + DESKTOP_DRAG_REGION_CLASS}>
      {isMobile && (
        <button
          type="button"
          aria-label={t("workbenchBar.openNav")}
          onClick={onToggle}
        >
          <PanelLeft size={17} />
        </button>
      )}
      <span className={s.heading}>{key ? t(key) : t("nav.settings")}</span>
      <div className={s.right + " " + DESKTOP_NO_DRAG_CLASS}>
        <button
          type="button"
          aria-label={t("workbenchBar.search")}
          aria-keyshortcuts="Control+k Meta+k"
          onClick={() => setOpen(true)}
        >
          <Search size={16} strokeWidth={1.7} />
          {!isMobile && (
            <>
              {t("workbenchBar.search")}
              <kbd>Ctrl K</kbd>
            </>
          )}
        </button>
        <AvatarDropdown
          user={user}
          onUserChange={setUser}
          placement="workspace"
          compact={isMobile}
        />
      </div>
      {open && (
        <SearchPanel
          key={user?.id}
          items={items}
          close={() => setOpen(false)}
        />
      )}
    </header>
  );
}
