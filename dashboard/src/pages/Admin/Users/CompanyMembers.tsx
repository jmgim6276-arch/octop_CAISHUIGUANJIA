import { useCallback, useEffect, useState } from "react";
import { Alert, Button, List, Popconfirm, Space, Spin, Tag } from "antd";
import { useTranslation } from "react-i18next";
import {
  companyMembersApi,
  type CompanyAccount,
} from "../../../api/modules/companyAccounts";
import AccountForms, {
  type AccountForm,
} from "../../CompanyAccounts/AccountForms";
import { apiErrorMessage } from "../../../utils/apiError";
import { useServerTimezone } from "../../../hooks/useServerTimezone";
import PageShell from "../../../layouts/PageShell";

export default function CompanyMembers() {
  const { t } = useTranslation();
  const zone = useServerTimezone();
  const [account, setAccount] = useState<CompanyAccount | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [operation, setOperation] = useState<AccountForm | null>(null);
  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setAccount(await companyMembersApi.current());
    } catch (err) {
      setError(apiErrorMessage(err, t("companyAccounts.loadFailed"), t));
    } finally {
      setLoading(false);
    }
  }, [t]);
  useEffect(() => {
    void load();
  }, [load]);
  const toggle = async (id: string, enabled: boolean) => {
    setBusy(true);
    setError("");
    try {
      await companyMembersApi.setEnabled(id, enabled);
      await load();
    } catch (err) {
      setError(apiErrorMessage(err, t("companyAccounts.saveFailed"), t));
    } finally {
      setBusy(false);
    }
  };
  return (
    <PageShell title={t("companyAccounts.customerMembers")}>
      <Space direction="vertical" size="large" style={{ width: "100%" }}>
        <div>
          <p>{t("companyAccounts.customerMembersHint")}</p>
        </div>
        {error && <Alert type="error" showIcon message={error} />}
        <Space wrap>
          <Button
            type="primary"
            disabled={!account || loading || busy || !!operation}
            onClick={() => account && setOperation({ kind: "member", account })}
          >
            {t("companyAccounts.addMember")}
          </Button>
          <Button
            disabled={busy || !!operation}
            loading={loading}
            onClick={() => void load()}
          >
            {t("companyAccounts.refresh")}
          </Button>
        </Space>
        {loading && !account ? (
          <Spin />
        ) : (
          account && (
            <List
              dataSource={account.members}
              renderItem={(member) => (
                <List.Item>
                  <Space direction="vertical" style={{ width: "100%" }}>
                    <Space wrap>
                      <strong>{member.display_name || member.username}</strong>
                      <span>{member.username}</span>
                      <Tag>
                        {t(
                          member.kind === "owner"
                            ? "companyAccounts.owner"
                            : "companyAccounts.member",
                        )}
                      </Tag>
                      <Tag>
                        {t(
                          member.enabled
                            ? "companyAccounts.enabled"
                            : "companyAccounts.disabled",
                        )}
                      </Tag>
                    </Space>
                    {member.kind !== "owner" && (
                      <Space wrap>
                        <Button
                          disabled={busy || loading || !!operation}
                          onClick={() =>
                            setOperation({ kind: "reset", account, member })
                          }
                        >
                          {t("companyAccounts.resetPassword")}
                        </Button>
                        <Popconfirm
                          title={t(
                            member.enabled
                              ? "companyAccounts.disableMemberConfirm"
                              : "companyAccounts.enableMemberConfirm",
                          )}
                          onConfirm={() =>
                            toggle(member.member_id, !member.enabled)
                          }
                        >
                          <Button
                            disabled={busy || loading || !!operation}
                            danger={!!member.enabled}
                          >
                            {t(
                              member.enabled
                                ? "companyAccounts.disable"
                                : "companyAccounts.enable",
                            )}
                          </Button>
                        </Popconfirm>
                      </Space>
                    )}
                  </Space>
                </List.Item>
              )}
            />
          )
        )}
      </Space>
      {operation && (
        <AccountForms
          operation={operation}
          zone={zone}
          memberApi={companyMembersApi}
          onClose={() => setOperation(null)}
          onSaved={async () => {
            setOperation(null);
            await load();
          }}
        />
      )}
    </PageShell>
  );
}
