import { useNavigate } from "react-router-dom";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import { authApi } from "../../api/modules/auth";
import { clearAuthToken } from "../../api/request";
import { applyGuestLocale } from "../../utils/locale";
import { useState } from "react";
import { Button, Popconfirm, Spin, Tooltip } from "antd";
import {
  BookOpen,
  FileText,
  PanelsTopLeft,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Settings2,
  LogOut,
  X,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import type {
  ContractDialog,
  ContractRecord,
} from "../../api/modules/contracts";
import { when } from "./when";
import s from "./index.module.less";

interface Props {
  records?: ContractRecord[];
  detail?: ContractRecord;
  dialogs?: ContractDialog[];
  failed: boolean;
  retry: () => void;
  selected: string;
  list: boolean;
  busy: boolean;
  open: (id: string) => void;
  showRecords: () => void;
  remove: (id: string) => Promise<void>;
  templates: boolean;
  showTemplates: () => void;
  onSettings: () => void;
}
export default function Directory({
  dialogs,
  records,
  detail,
  failed,
  retry,
  selected,
  list,
  busy,
  open,
  showRecords,
  remove,
  templates,
  showTemplates,
  onSettings,
}: Props) {
  const { t, i18n } = useTranslation(undefined, { keyPrefix: "contracts" });
  const user = useCurrentUser();
  const levels = new Map(records?.map((row) => [row.id, row.top_level]));
  if (detail) levels.set(detail.id, detail.top_level);
  const name = user?.display_name || user?.username;
  const navigate = useNavigate();
  async function logout() {
    await authApi.logout();
    clearAuthToken();
    await applyGuestLocale();
    navigate("/login", { replace: true });
  }
  const [rail, setRail] = useState(false);
  const [overlay, setOverlay] = useState(false);
  const close = () => setOverlay(false);
  const start = () => {
    open("");
    close();
  };
  const expand = <PanelLeftOpen size={17} />;
  return (
    <>
      <div className={s.mobileTitle}>
        <Button
          type="text"
          size="small"
          aria-label={t("expand")}
          icon={expand}
          onClick={() => {
            setOverlay(true);
            setRail(false);
          }}
        />
        {t("heading")}
      </div>
      {overlay && (
        <button
          className={s.shade}
          onClick={close}
          aria-label={t("collapse")}
        />
      )}
      <nav
        className={s.directory}
        aria-label={t("directory")}
        data-rail={rail}
        data-open={overlay}
        onKeyDown={(e) => {
          if (e.key === "Escape" && overlay) close();
        }}
      >
        <div className={s.brand}>
          {!rail && (
            <button className={s.home} onClick={start} disabled={busy}>
              {t("heading")}
            </button>
          )}
          <Button
            size="small"
            type="text"
            aria-label={t(rail ? "expand" : "collapse")}
            icon={rail ? expand : <PanelLeftClose size={17} />}
            onClick={() => {
              if (overlay) close();
              else setRail(!rail);
            }}
          />
        </div>
        {!rail && name && (
          <div className={s.identity} title={name}>
            {name}
          </div>
        )}
        <Button
          type="primary"
          className={s.newChat}
          icon={<Plus size={16} />}
          title={t("newDialog")}
          aria-label={t("newDialog")}
          onClick={start}
          disabled={busy}
        >
          {!rail && t("newDialog")}
        </Button>
        <button
          type="button"
          className={s.navItem}
          aria-current={list ? "page" : undefined}
          title={t("workbench")}
          aria-label={t("workbench")}
          onClick={() => {
            showRecords();
            close();
          }}
          disabled={busy}
        >
          <PanelsTopLeft size={16} />
          {!rail && t("workbench")}
        </button>
        <button
          type="button"
          className={s.navItem}
          title={t("templates")}
          aria-label={t("templates")}
          aria-current={templates ? "page" : undefined}
          disabled={busy}
          onClick={() => {
            showTemplates();
            close();
          }}
        >
          <BookOpen size={16} />
          {!rail && t("templates")}
        </button>
        <div className={s.sessionList}>
          {!rail &&
            (failed ? (
              <div className={s.noDialogs}>
                <p>{t("dialogLoadError")}</p>
                <Button size="small" onClick={retry}>
                  {t("retry")}
                </Button>
              </div>
            ) : !dialogs ? (
              <Spin size="small" />
            ) : !dialogs.length ? (
              <div className={s.noDialogs}>
                <b>{t("noDialogs")}</b>
                <p>{t("firstMessage")}</p>
              </div>
            ) : (
              dialogs.map((d) => (
                <div
                  key={d.id}
                  className={s.dialogRow}
                  data-current={selected === d.id}
                >
                  <button
                    type="button"
                    className={s.dialogTitle}
                    onKeyDown={(e) => {
                      if (
                        !["ArrowUp", "ArrowDown", "Home", "End"].includes(e.key)
                      )
                        return;
                      const buttons = Array.from(
                        e.currentTarget
                          .closest("nav")
                          ?.querySelectorAll<HTMLButtonElement>(
                            "[data-session]",
                          ) ?? [],
                      );
                      const count = buttons.length;
                      const i = buttons.indexOf(e.currentTarget);
                      if (i < 0) return;
                      e.preventDefault();
                      e.stopPropagation();
                      const next =
                        e.key === "Home"
                          ? 0
                          : e.key === "End"
                          ? count - 1
                          : (i + (e.key === "ArrowUp" ? -1 : 1) + count) %
                            count;
                      buttons[next].focus();
                    }}
                    data-session={d.id}
                    disabled={busy}
                    onClick={() => {
                      open(d.id);
                      close();
                    }}
                    title={d.title}
                  >
                    <span>{d.title}</span>
                    {d.record_id && levels.get(d.record_id) ? (
                      <b
                        title={t("rvRiskHint")}
                        className={s.badge}
                        data-level={levels.get(d.record_id)}
                      >
                        {levels.get(d.record_id)}
                      </b>
                    ) : (
                      d.record_id && (
                        <FileText size={13} aria-label={t("linked")} />
                      )
                    )}
                    <time dateTime={d.updated_at}>
                      {when(d.updated_at, i18n.language)}
                    </time>
                  </button>
                  <Popconfirm
                    title={t("dialogDeleteTitle")}
                    description={t("dialogDeleteHint")}
                    okText={t("remove")}
                    cancelText={t("cancel")}
                    okButtonProps={{ danger: true }}
                    onConfirm={() => remove(d.id)}
                  >
                    <Button
                      className={s.removeDialog}
                      type="text"
                      size="small"
                      danger
                      aria-label={t("removeDialog") + " " + d.title}
                      icon={<X size={14} />}
                      disabled={busy}
                    />
                  </Popconfirm>
                </div>
              ))
            ))}
        </div>
        <Tooltip title={rail ? t("settings") : undefined}>
          <button
            type="button"
            className={s.navItem}
            aria-label={t("settings")}
            onClick={() => {
              close();
              onSettings();
            }}
          >
            <Settings2 size={16} />
            {!rail && t("settings")}
          </button>
        </Tooltip>
        {user && (
          <Popconfirm
            title={t("signOutPrompt")}
            okText={t("logout")}
            cancelText={t("cancel")}
            onConfirm={logout}
          >
            <button
              type="button"
              className={s.navItem}
              disabled={busy}
              aria-label={t("logout")}
              title={t("logout")}
            >
              <LogOut size={16} />
              {!rail && t("exit")}
            </button>
          </Popconfirm>
        )}
      </nav>
    </>
  );
}
