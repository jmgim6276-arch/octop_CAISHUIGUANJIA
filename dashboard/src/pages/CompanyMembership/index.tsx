import ForgotPasswordModal from "../Login/ForgotPasswordModal";
import PendingInvitation from "./PendingInvitation";
import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Checkbox, List, Popconfirm, Space, Spin } from "antd";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import {
  companyMembershipApi,
  type MembershipState,
} from "../../api/modules/companyMembership";
import { clearAuthToken } from "../../api/request";
import { authApi } from "../../api/modules/auth";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import { formatServerDateTime } from "../../utils/formatMessageTime";
import { apiErrorMessage } from "../../utils/apiError";
import ForbiddenPage from "../../components/ForbiddenPage";
import PageShell from "../../layouts/PageShell";
import ExportRecords from "./ExportRecords";

export default function CompanyMembershipPage() {
  const { t } = useTranslation();
  const initialUser = useCurrentUser();
  const [user, setUser] = useState(initialUser);
  const navigate = useNavigate();
  // This page must not fetch settings or business APIs for restricted sessions.
  const zone = "UTC";
  const [state, setState] = useState<MembershipState | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [resetPassword, setResetPassword] = useState(false);
  const [error, setError] = useState("");
  const [consent, setConsent] = useState(false);
  const [offline, setOffline] = useState(false);
  const [progress, setProgress] = useState<
    "waiting_for_tasks" | "offline_confirmation_required" | "completed" | null
  >(null);
  const pending = useRef(false);
  const generation = useRef(0);
  const invalidate = useCallback(() => {
    generation.current++;
  }, []);
  const changeId = useRef(crypto.randomUUID());
  const load = useCallback(async () => {
    const current = ++generation.current;
    setLoading(true);
    setError("");
    setState(null);
    setConsent(false);
    setOffline(false);
    setProgress(null);
    changeId.current = crypto.randomUUID();
    try {
      const [result, profile] = await Promise.all([
        companyMembershipApi.state(),
        authApi.me(),
      ]);
      if (current === generation.current) {
        setState(result);
        setUser(profile);
      }
    } catch (err) {
      if (current === generation.current)
        setError(apiErrorMessage(err, t("companyAccounts.loadFailed"), t));
    } finally {
      if (current === generation.current) setLoading(false);
    }
  }, [t]);
  useEffect(() => {
    if (user?.company_auth_mode === "client") void load();
    return invalidate;
  }, [load, invalidate, user?.company_auth_mode]);
  const mutate = async (
    operation: () => Promise<{
      state:
        | "waiting_for_tasks"
        | "offline_confirmation_required"
        | "completed";
    }>,
  ) => {
    if (pending.current) return;
    pending.current = true;
    setBusy(true);
    setError("");
    try {
      const result = await operation();
      setProgress(result.state);
      if (result.state === "completed") clearAuthToken();
    } catch (err) {
      setError(apiErrorMessage(err, t("companyAccounts.saveFailed"), t));
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };
  if (user?.company_auth_mode !== "client") return <ForbiddenPage />;
  return (
    <PageShell title={t("companyMembership.myMembership")}>
      <ForgotPasswordModal
        companyAccount
        open={resetPassword}
        onClose={() => setResetPassword(false)}
      />
      <Space
        direction="vertical"
        size="large"
        style={{ width: "100%", maxWidth: 760, padding: 20 }}
      >
        {!loading &&
          state &&
          user.company_account?.access !== "restricted" &&
          progress !== "completed" && (
            <Button disabled={busy} onClick={() => navigate("/chat")}>
              {t("companyMembership.returnWorkspace")}
            </Button>
          )}
        <p>
          {user.company_account?.account_name} · {user.username}
        </p>
        <Button
          disabled={busy}
          onClick={async () => {
            if (pending.current) return;
            pending.current = true;
            setBusy(true);
            try {
              await authApi.logout();
              clearAuthToken();
              navigate("/login", { replace: true });
            } catch (err) {
              setError(
                apiErrorMessage(err, t("companyAccounts.saveFailed"), t),
              );
            } finally {
              pending.current = false;
              setBusy(false);
            }
          }}
        >
          {t("auth.logout")}
        </Button>
        {user.company_account?.access === "restricted" && (
          <>
            <Alert
              type="warning"
              showIcon
              message={t("companyMembership.restrictedHint")}
            />
            <p>
              {t("companyMembership.entitlementExpiry")} ·{" "}
              {formatServerDateTime(user.company_account.expires_at, zone)} UTC
            </p>
            <Button disabled={busy} onClick={() => navigate("/company-invite")}>
              {t("companyMembership.useInvitation")}
            </Button>
            {state?.activation_request &&
            state.activation_request.resolved_at === null ? (
              <Alert
                type="info"
                message={t("companyMembership.activationPending")}
              />
            ) : (
              <Button
                disabled={busy || loading || !state}
                onClick={async () => {
                  if (pending.current) return;
                  pending.current = true;
                  setBusy(true);
                  setError("");
                  try {
                    await companyMembershipApi.requestActivation();
                    await load();
                  } catch (err) {
                    setError(
                      apiErrorMessage(err, t("companyAccounts.saveFailed"), t),
                    );
                  } finally {
                    pending.current = false;
                    setBusy(false);
                  }
                }}
              >
                {t("companyMembership.requestActivation")}
              </Button>
            )}
          </>
        )}
        {error && <Alert type="error" showIcon message={error} />}
        {progress === "completed" ? (
          <>
            <Alert
              type="success"
              showIcon
              message={t("companyMembership.changeCompleted")}
            />
            <Button
              type="primary"
              onClick={() => navigate("/login", { replace: true })}
            >
              {t("companyMembership.signInAgain")}
            </Button>
          </>
        ) : (
          <>
            <Button
              loading={loading}
              disabled={busy}
              onClick={() => void load()}
            >
              {t("companyAccounts.refresh")}
            </Button>
            {loading ? (
              <Spin />
            ) : (
              state && (
                <>
                  <p>{t(`companyMembership.origin_${state.origin}`)}</p>
                  <ExportRecords />
                  {!!state.password_reset_requested_at && (
                    <Alert
                      type="info"
                      showIcon
                      message={t("companyMembership.passwordResetNotice")}
                      action={
                        <Button
                          disabled={busy}
                          onClick={() => setResetPassword(true)}
                        >
                          {t("companyMembership.resetOwnPassword")}
                        </Button>
                      }
                    />
                  )}
                  {state.pending_invitation && (
                    <PendingInvitation
                      key={state.pending_invitation.invite_id}
                      invitation={state.pending_invitation}
                      busy={busy}
                      onResume={(archive, offline) =>
                        void mutate(() =>
                          companyMembershipApi.resumeInvitation(
                            state.pending_invitation!.invite_id,
                            archive,
                            offline,
                          ),
                        )
                      }
                      onCancel={async () => {
                        if (pending.current) return;
                        pending.current = true;
                        setBusy(true);
                        setError("");
                        try {
                          await companyMembershipApi.cancelInvitation(
                            state.pending_invitation!.invite_id,
                          );
                          await load();
                        } catch (err) {
                          setError(
                            apiErrorMessage(
                              err,
                              t("companyAccounts.saveFailed"),
                              t,
                            ),
                          );
                        } finally {
                          pending.current = false;
                          setBusy(false);
                        }
                      }}
                    />
                  )}

                  {user.company_account?.access !== "restricted" && (
                    <List
                      header={t("companyMembership.receivedOwnership")}
                      dataSource={state.ownership_requests.filter(
                        (item) => item.target_user_id === state.user_id,
                      )}
                      locale={{
                        emptyText: t("companyMembership.noOwnershipRequests"),
                      }}
                      renderItem={(item) => (
                        <List.Item>
                          <Space wrap>
                            <span>
                              {item.source_username} ·{" "}
                              {formatServerDateTime(item.expires_at, zone)}
                            </span>
                            <Popconfirm
                              title={t(
                                "companyMembership.acceptOwnershipConfirm",
                              )}
                              onConfirm={() =>
                                mutate(() =>
                                  companyMembershipApi.acceptOwnership(
                                    item.transfer_id,
                                  ),
                                )
                              }
                              disabled={busy}
                            >
                              <Button disabled={busy}>
                                {t("companyMembership.acceptOwnership")}
                              </Button>
                            </Popconfirm>
                          </Space>
                        </List.Item>
                      )}
                    />
                  )}
                  {state.origin !== "personal" ? (
                    <Alert
                      type="info"
                      message={t("companyMembership.exitUnavailable")}
                    />
                  ) : state.independent_account_id === state.account_id ? (
                    <Alert
                      type="info"
                      message={t("companyMembership.alreadyIndependent")}
                    />
                  ) : (
                    <>
                      <Alert
                        type="warning"
                        showIcon
                        message={t("companyMembership.exitHint")}
                      />
                      {state.kind === "owner" && (
                        <Alert
                          type="info"
                          message={t("companyMembership.exitOwnerHint")}
                        />
                      )}
                      <Checkbox
                        checked={consent}
                        disabled={busy}
                        onChange={(event) => setConsent(event.target.checked)}
                      >
                        {t("companyMembership.exitConsent")}
                      </Checkbox>
                      {progress && (
                        <Alert
                          type="warning"
                          showIcon
                          message={t(`companyMembership.transfer_${progress}`)}
                        />
                      )}
                      {progress === "offline_confirmation_required" && (
                        <Checkbox
                          checked={offline}
                          disabled={busy}
                          onChange={(event) => setOffline(event.target.checked)}
                        >
                          {t("companyMembership.offlineConsent")}
                        </Checkbox>
                      )}
                      <Button
                        danger
                        disabled={
                          busy ||
                          !consent ||
                          (progress === "offline_confirmation_required" &&
                            !offline)
                        }
                        loading={busy}
                        onClick={() =>
                          void mutate(() =>
                            companyMembershipApi.exit(
                              changeId.current,
                              state.membership_version,
                              offline,
                            ),
                          )
                        }
                      >
                        {t("companyMembership.exitCompany")}
                      </Button>
                    </>
                  )}
                </>
              )
            )}
          </>
        )}
      </Space>
    </PageShell>
  );
}
