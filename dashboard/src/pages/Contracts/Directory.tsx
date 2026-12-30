import { useState } from "react";
import { Button, Modal, Popconfirm, Spin, Tooltip } from "antd";
import {
  BookOpen,
  FileText,
  PanelsTopLeft,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Settings2,
  X,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import type {
  ContractDialog,
  ContractOptions,
} from "../../api/modules/contracts";
import ScanOptions from "./ScanOptions";
import s from "./index.module.less";

interface Props {
  dialogs?: ContractDialog[];
  failed: boolean;
  retry: () => void;
  selected: string;
  list: boolean;
  busy: boolean;
  open: (id: string) => void;
  showRecords: () => void;
  remove: (id: string) => Promise<void>;
  sample: () => Promise<void>;
  defaults: ContractOptions;
  setDefaults: (next: ContractOptions) => void;
}
export default function Directory({
  dialogs,
  failed,
  retry,
  selected,
  list,
  busy,
  open,
  showRecords,
  remove,
  sample,
  defaults,
  setDefaults,
}: Props) {
  const { t, i18n } = useTranslation(undefined, { keyPrefix: "contracts" });
  const [rail, setRail] = useState(false);
  const [overlay, setOverlay] = useState(false);
  const [settings, setSettings] = useState<ContractOptions>();
  const [templates, setTemplates] = useState(false);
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
          onClick={() => setTemplates(true)}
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
                    disabled={busy}
                    onClick={() => {
                      open(d.id);
                      close();
                    }}
                    title={d.title}
                  >
                    <span>{d.title}</span>
                    {d.record_id && (
                      <FileText size={13} aria-label={t("linked")} />
                    )}
                    <time dateTime={d.updated_at}>
                      {new Date(d.updated_at).toLocaleDateString(
                        i18n.language,
                        { month: "numeric", day: "numeric" },
                      )}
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
            onClick={() => setSettings(defaults)}
          >
            <Settings2 size={16} />
            {!rail && t("settings")}
          </button>
        </Tooltip>
      </nav>
      <Modal
        open={!!settings}
        title={t("settings")}
        onCancel={() => setSettings(undefined)}
        onOk={() => {
          if (settings) setDefaults(settings);
          setSettings(undefined);
          close();
        }}
        okText={t("saveSettings")}
        cancelText={t("cancel")}
      >
        <p>{t("settingsHint")}</p>
        {settings && (
          <div className={s.fields}>
            <ScanOptions
              value={settings}
              setValue={setSettings}
              disabled={busy}
            />
          </div>
        )}
      </Modal>
      <Modal
        title={t("templates")}
        open={templates}
        onCancel={() => setTemplates(false)}
        footer={null}
      >
        <p>{t("templateScope")}</p>
        <Button
          icon={<FileText size={15} />}
          onClick={() => {
            setTemplates(false);
            close();
            void sample();
          }}
        >
          {t("exampleTemplate")}
        </Button>
      </Modal>
    </>
  );
}
