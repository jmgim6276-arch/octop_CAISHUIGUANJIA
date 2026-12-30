import { lazy, Suspense, useEffect, useState } from "react";
import { Button, Modal, Spin, Tabs } from "antd";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import type { ContractOptions } from "../../api/modules/contracts";
import { providerApi } from "../../api/modules/provider";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import { navAllowed } from "../../utils/permissions";
import ScanOptions from "./ScanOptions";
import s from "./index.module.less";

const CustomMcpTab = lazy(() =>
  import("../Agent/Connectors/CustomMcpTab").then((module) => ({
    default: module.CustomMcpTab,
  })),
);
export type SettingsTab = "model" | "law" | "local";
function Models() {
  const { t } = useTranslation(undefined, { keyPrefix: "contracts" });
  const [active, setActive] = useState<string>();
  const navigate = useNavigate();
  useEffect(() => {
    let live = true;
    providerApi
      .getActiveModels()
      .then((x) => {
        if (live) setActive(x.active_llm?.model || t("noModel"));
      })
      .catch(() => {
        if (live) setActive(t("modelUnavailable"));
      });
    return () => {
      live = false;
    };
  }, [t]);
  return (
    <>
      <p>{t("hostModels")}</p>
      <p>
        {t("currentModel")} · {active ?? "…"}
      </p>
      <Button onClick={() => navigate("/admin/models")}>
        {t("manageModel")}
      </Button>
    </>
  );
}

export default function Settings({
  initial,
  defaults,
  save,
  close,
}: {
  initial: SettingsTab;
  defaults: ContractOptions;
  save: (value: ContractOptions) => void;
  close: () => void;
}) {
  const { t } = useTranslation(undefined, { keyPrefix: "contracts" });
  const [settings, setSettings] = useState(defaults);
  const [tab, setTab] = useState<string>(initial);
  const user = useCurrentUser();
  const restricted = <p>{t("askAdmin")}</p>;
  return (
    <Modal
      open
      width={760}
      title={t("settings")}
      onCancel={close}
      styles={{ body: { maxHeight: "68vh", overflowY: "auto" } }}
      footer={tab === "local" ? undefined : null}
      okText={t("saveSettings")}
      cancelText={t("cancel")}
      onOk={() => {
        save(settings);
        close();
      }}
    >
      <Tabs
        activeKey={tab}
        onChange={setTab}
        items={[
          {
            key: "model",
            label: t("providersTab"),
            children: navAllowed(user, "models") ? <Models /> : restricted,
          },
          {
            key: "law",
            label: t("legalTab"),
            children: navAllowed(user, "connectors") ? (
              <>
                <p>{t("lawScope")}</p>
                <Suspense fallback={<Spin size="small" />}>
                  <CustomMcpTab />
                </Suspense>
              </>
            ) : (
              restricted
            ),
          },
          {
            key: "local",
            label: t("local"),
            children: (
              <>
                <p>{t("settingsHint")}</p>
                <div className={s.fields}>
                  <ScanOptions
                    value={settings}
                    setValue={setSettings}
                    disabled={false}
                  />
                </div>
              </>
            ),
          },
        ]}
      />
    </Modal>
  );
}
