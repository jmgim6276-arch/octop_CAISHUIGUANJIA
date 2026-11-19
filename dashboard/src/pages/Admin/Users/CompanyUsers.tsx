import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Alert, List, Tag } from "antd";
import { Users, LogIn } from "lucide-react";
import PageShell from "../../../layouts/PageShell";
import TabBar, { type TabBarItem } from "../../../components/TabLabel/TabBar";
import CompanyMembers from "./CompanyMembers";

const tabs: TabBarItem<"local" | "login">[] = [
  { key: "local", labelKey: "adminUsers.tabLocal", icon: Users },
  { key: "login", labelKey: "companyMembers.loginMethods", icon: LogIn },
];
const providers = ["feishu", "wecom", "dingtalk", "oidc", "ldap"] as const;
const titles = {
  feishu: "adminUsers.tabFeishu",
  wecom: "adminUsers.tabWecom",
  dingtalk: "adminUsers.tabDingtalk",
  oidc: "adminUsers.tabOidc",
  ldap: "adminUsers.tabLdap",
};

export default function CompanyUsers() {
  const { t } = useTranslation();
  const [tab, setTab] = useState<"local" | "login">("local");
  return (
    <PageShell.Tabbed
      title={t("pageShell.adminUsers.title")}
      subtitle={t("companyMembers.identityAuthority")}
      tabBar={<TabBar tabs={tabs} activeKey={tab} onChange={setTab} />}
    >
      {tab === "local" ? (
        <CompanyMembers embedded />
      ) : (
        <>
          <Alert
            type="info"
            showIcon
            message={t("companyMembers.loginStagedHint")}
          />
          <List
            dataSource={["builtin", ...providers]}
            renderItem={(provider) => (
              <List.Item
                extra={
                  <Tag>
                    {t(
                      provider === "builtin"
                        ? "companyMembers.loginAvailable"
                        : "companyMembers.loginPending",
                    )}
                  </Tag>
                }
              >
                <List.Item.Meta
                  title={t(
                    provider === "builtin"
                      ? "adminUsers.tabLocal"
                      : titles[provider as (typeof providers)[number]],
                  )}
                  description={t(
                    provider === "builtin"
                      ? "companyMembers.builtinLoginHint"
                      : "companyMembers.providerPendingHint",
                  )}
                />
              </List.Item>
            )}
          />
        </>
      )}
    </PageShell.Tabbed>
  );
}
