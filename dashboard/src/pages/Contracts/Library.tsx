import { lazy, Suspense, useState } from "react";
import { Spin, Tabs } from "antd";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";
import s from "./index.module.less";

const ContractTemplates = lazy(() => import("./ContractTemplates"));
const RulesTab = lazy(() => import("./RulesTab"));

export default function Library({
  initialFile,
  onFileUsed,
  onDraft,
}: {
  initialFile?: File;
  onFileUsed: () => void;
  onDraft: (title: string, id: string) => void;
}) {
  const { t } = useTranslation(undefined, { keyPrefix: "contracts" });
  const [params, setParams] = useSearchParams();
  const [checking, setChecking] = useState(false);
  const route = params.get("template") || "";
  const tab = params.get("tab") === "rules" ? "rules" : "tpl";
  return (
    <main className={s.templates} data-checking={checking}>
      {!checking && (
        <>
          <h2>{t("templates")}</h2>
          <Tabs
            activeKey={tab}
            onChange={(key) => {
              const next = new URLSearchParams(params);
              next.delete("template");
              next.set("tab", key);
              setParams(next);
            }}
            items={[
              { key: "tpl", label: t("templatesTab") },
              { key: "rules", label: t("rulesTab") },
            ]}
          />
        </>
      )}
      <div className={s.templateContent}>
        <Suspense fallback={<Spin />}>
          {tab === "rules" ? (
            <RulesTab />
          ) : (
            <ContractTemplates
              key={route}
              route={route}
              onRoute={(step) => {
                const next = new URLSearchParams(params);
                if (step) next.set("template", step);
                else next.delete("template");
                setParams(next, { replace: !!route });
              }}
              initialFile={initialFile}
              onFileUsed={onFileUsed}
              onDraft={onDraft}
              onChecking={setChecking}
            />
          )}
        </Suspense>
      </div>
    </main>
  );
}
