import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, List, Popconfirm, Space, Spin, Tag } from "antd";
import { useTranslation } from "react-i18next";
import {
  companyMembershipApi,
  type ManagedMember,
  type MembershipState,
} from "../../../api/modules/companyMembership";
import { apiErrorMessage } from "../../../utils/apiError";
import { useServerTimezone } from "../../../hooks/useServerTimezone";
import { formatServerDateTime } from "../../../utils/formatMessageTime";
import PageShell from "../../../layouts/PageShell";
import CompanyInvitations from "./CompanyInvitations";

export default function CompanyMembers({
  embedded = false,
}: {
  embedded?: boolean;
}) {
  const { t } = useTranslation();
  const zone = useServerTimezone();
  const [state, setState] = useState<MembershipState | null>(null);
  const [members, setMembers] = useState<ManagedMember[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  const mutation = useRef(false);
  const invalidate = useCallback(() => {
    generation.current++;
  }, []);
  const load = useCallback(async () => {
    const current = ++generation.current;
    setLoading(true);
    setError("");
    try {
      const identity = await companyMembershipApi.state();
      const result =
        identity.kind === "owner" || identity.member_role === "admin"
          ? await companyMembershipApi.members()
          : { members: [] };
      if (current !== generation.current) return;
      setState(identity);
      setMembers(result.members);
    } catch (err) {
      if (current !== generation.current) return;
      setState(null);
      setMembers([]);
      setError(apiErrorMessage(err, t("companyAccounts.loadFailed"), t));
    } finally {
      if (current === generation.current) setLoading(false);
    }
  }, [t]);
  useEffect(() => {
    void load();
    return invalidate;
  }, [load, invalidate]);
  const act = async (operation: () => Promise<unknown>, success: string) => {
    if (mutation.current) return;
    mutation.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await operation();
      setNotice(success);
      await load();
    } catch (err) {
      setError(apiErrorMessage(err, t("companyAccounts.saveFailed"), t));
    } finally {
      mutation.current = false;
      setBusy(false);
    }
  };
  const content = (
    <>
      <Space
        direction="vertical"
        size="large"
        style={{ width: "100%", minWidth: 0 }}
      >
        <p>{t("companyMembership.membersHint")}</p>
        {error && <Alert type="error" showIcon message={error} />}
        {notice && <Alert type="success" showIcon message={notice} />}
        {state && (state.kind === "owner" || state.member_role === "admin") && (
          <CompanyInvitations />
        )}
        <Space wrap>
          <Button disabled={busy} loading={loading} onClick={() => void load()}>
            {t("companyAccounts.refresh")}
          </Button>
        </Space>
        {loading && !state ? (
          <Spin />
        ) : (
          state && (
            <List
              dataSource={members}
              locale={{ emptyText: t("companyMembership.noManagedMembers") }}
              renderItem={(member) => {
                const owner = state.kind === "owner";
                const manageable =
                  member.user_id !== state.user_id &&
                  member.kind !== "owner" &&
                  (owner ||
                    (state.member_role === "admin" &&
                      member.member_role === "member"));
                return (
                  <List.Item>
                    <Space
                      direction="vertical"
                      style={{
                        width: "100%",
                        minWidth: 0,
                        overflowWrap: "anywhere",
                      }}
                    >
                      <Space wrap>
                        <strong>
                          {member.display_name || member.username}
                        </strong>
                        {member.display_name && <span>{member.username}</span>}
                        <Tag>
                          {t(
                            member.kind === "owner"
                              ? "companyAccounts.owner"
                              : `companyMembership.role_${member.member_role}`,
                          )}
                        </Tag>
                        <Tag>
                          {t(
                            member.enabled
                              ? "companyAccounts.enabled"
                              : "companyAccounts.disabled",
                          )}
                        </Tag>
                        <Tag>
                          {t(`companyMembership.origin_${member.origin}`)}
                        </Tag>
                      </Space>
                      <span>
                        {t("companyMembership.sessions", {
                          count: member.active_sessions,
                        })}{" "}
                        · {t("companyMembership.lastSeen")}:{" "}
                        {member.last_seen === null
                          ? t("companyMembership.never")
                          : formatServerDateTime(member.last_seen, zone)}
                      </span>
                      {manageable && (
                        <Space wrap>
                          <Popconfirm
                            title={t("companyMembership.passwordNoticeConfirm")}
                            onConfirm={() =>
                              act(
                                () =>
                                  companyMembershipApi.passwordNotice(
                                    member.user_id,
                                  ),
                                t("companyMembership.passwordNoticeSent"),
                              )
                            }
                          >
                            <Button disabled={busy || loading}>
                              {t("companyMembership.passwordNotice")}
                            </Button>
                          </Popconfirm>
                          <Popconfirm
                            title={t(
                              member.enabled
                                ? "companyAccounts.disableMemberConfirm"
                                : "companyAccounts.enableMemberConfirm",
                            )}
                            onConfirm={() =>
                              act(
                                () =>
                                  companyMembershipApi.setEnabled(
                                    member.user_id,
                                    !member.enabled,
                                  ),
                                t("companyMembership.saved"),
                              )
                            }
                          >
                            <Button
                              disabled={busy || loading}
                              danger={!!member.enabled}
                            >
                              {t(
                                member.enabled
                                  ? "companyAccounts.disable"
                                  : "companyAccounts.enable",
                              )}
                            </Button>
                          </Popconfirm>
                          {owner && (
                            <>
                              <Popconfirm
                                title={t("companyMembership.roleConfirm")}
                                onConfirm={() =>
                                  act(
                                    () =>
                                      companyMembershipApi.setRole(
                                        member.user_id,
                                        member.member_role === "admin"
                                          ? "member"
                                          : "admin",
                                      ),
                                    t("companyMembership.saved"),
                                  )
                                }
                              >
                                <Button disabled={busy || loading}>
                                  {t(
                                    member.member_role === "admin"
                                      ? "companyMembership.removeAdmin"
                                      : "companyMembership.makeAdmin",
                                  )}
                                </Button>
                              </Popconfirm>
                              <Popconfirm
                                title={t("companyMembership.ownershipConfirm")}
                                onConfirm={() =>
                                  act(
                                    () =>
                                      companyMembershipApi.requestOwnership(
                                        member.user_id,
                                      ),
                                    t("companyMembership.ownershipRequested"),
                                  )
                                }
                              >
                                <Button
                                  disabled={busy || loading || !member.enabled}
                                >
                                  {t("companyMembership.transferOwnership")}
                                </Button>
                              </Popconfirm>
                            </>
                          )}
                        </Space>
                      )}
                    </Space>
                  </List.Item>
                );
              }}
            />
          )
        )}
      </Space>
    </>
  );
  return embedded ? (
    content
  ) : (
    <PageShell title={t("companyAccounts.customerMembers")}>
      {content}
    </PageShell>
  );
}
