import { useEffect, useRef, useState } from "react";
import {
  Alert,
  Button,
  Descriptions,
  Form,
  Input,
  Space,
  Typography,
} from "antd";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import ProductBrand from "../../components/ProductBrand";
import { authApi } from "../../api/modules/auth";
import {
  companyMembershipApi,
  type InvitationPreview,
} from "../../api/modules/companyMembership";
import { apiErrorMessage } from "../../utils/apiError";
import { formatServerDateTime } from "../../utils/formatMessageTime";
import { invitationToken } from "./token";
import InvitationActivation from "./Activation";
import ExistingMember from "./ExistingMember";
import InstallerDownload from "./InstallerDownload";
import styles from "../Invite/invite.module.less";

export default function CompanyInvitePage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [input, setInput] = useState(
    () => new URLSearchParams(window.location.hash.slice(1)).get("token") || "",
  );
  const [mode, setMode] = useState<"client" | "authority" | null>(null);
  const [preview, setPreview] = useState<InvitationPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [activate, setActivate] = useState(false);
  const [existing, setExisting] = useState(false);
  const pending = useRef(false);
  useEffect(() => {
    // Remove the invitation secret from visible history after capturing it in memory.
    if (window.location.hash)
      window.history.replaceState(
        window.history.state,
        "",
        window.location.pathname,
      );
    let cancelled = false;
    void authApi
      .getAuthStatus()
      .then((status) => {
        if (cancelled) return;
        if (
          status.company_auth_mode === "client" ||
          status.company_auth_mode === "authority"
        )
          setMode(status.company_auth_mode);
        else setError(t("companyMembership.companyRequired"));
      })
      .catch((err) => {
        if (!cancelled)
          setError(apiErrorMessage(err, t("companyAccounts.loadFailed"), t));
      });
    return () => {
      cancelled = true;
    };
  }, [t]);
  const inspect = async () => {
    if (!mode || pending.current) return;
    const token = invitationToken(input);
    if (!token) {
      setError(t("companyMembership.invalidInvitation"));
      return;
    }
    pending.current = true;
    setBusy(true);
    setError("");
    setPreview(null);
    try {
      setPreview(await companyMembershipApi.preview(token, mode === "client"));
    } catch (err) {
      setError(
        apiErrorMessage(err, t("companyMembership.invalidInvitation"), t),
      );
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };
  return (
    <main className={styles.inviteShell}>
      <div className={styles.inviteShellInner}>
        <section
          className={styles.inviteCard}
          aria-labelledby="company-invite-heading"
        >
          <Space
            direction="vertical"
            size="large"
            style={{ width: "100%", minWidth: 0 }}
          >
            <ProductBrand />
            <Typography.Title id="company-invite-heading" level={2}>
              {t("companyMembership.joinTeam")}
            </Typography.Title>
            <p>{t("companyMembership.previewHint")}</p>
            {error && <Alert type="error" showIcon message={error} />}
            <Form layout="vertical" onFinish={() => void inspect()}>
              <Form.Item
                label={t("companyMembership.invitationLink")}
                htmlFor="company-invite-input"
              >
                <Input.TextArea
                  id="company-invite-input"
                  value={input}
                  onChange={(event) => {
                    setInput(event.target.value);
                    setPreview(null);
                    setActivate(false);
                    setExisting(false);
                  }}
                  disabled={busy}
                  autoSize={{ minRows: 2, maxRows: 4 }}
                  maxLength={2048}
                />
              </Form.Item>
              <Button
                type="primary"
                htmlType="submit"
                loading={busy}
                disabled={!mode || !input.trim()}
              >
                {t("companyMembership.previewInvitation")}
              </Button>
            </Form>
            {preview && (
              <>
                <Descriptions column={1} size="small">
                  <Descriptions.Item
                    label={t("companyMembership.targetCustomer")}
                  >
                    {preview.customer_name}
                  </Descriptions.Item>
                  <Descriptions.Item label={t("companyAccounts.owner")}>
                    {preview.owner_username || "—"}
                  </Descriptions.Item>
                  <Descriptions.Item
                    label={t("companyMembership.softwareExpires")}
                  >
                    {formatServerDateTime(preview.software_expires_at, "UTC")}{" "}
                    UTC
                  </Descriptions.Item>
                  <Descriptions.Item label={t("companyMembership.expires")}>
                    {formatServerDateTime(preview.invitation_expires_at, "UTC")}{" "}
                    UTC
                  </Descriptions.Item>
                </Descriptions>
                <p>{t("companyMembership.sharedRightsHint")}</p>
                {mode === "authority" && (
                  <InstallerDownload token={invitationToken(input)!} />
                )}
                <Alert
                  showIcon
                  type="info"
                  message={t(
                    mode === "client"
                      ? "companyMembership.clientJoinNext"
                      : "companyMembership.installJoinNext",
                  )}
                />
                {mode === "client" &&
                  preview.identity_origin === "personal" &&
                  !activate &&
                  (existing ? (
                    <ExistingMember token={invitationToken(input)!} />
                  ) : (
                    <Button type="primary" onClick={() => setExisting(true)}>
                      {t("companyMembership.existingMember")}
                    </Button>
                  ))}
                {!activate && !existing && preview.state !== "accepted" ? (
                  <Button onClick={() => setActivate(true)}>
                    {t("companyMembership.newMemberActivation")}
                  </Button>
                ) : activate ? (
                  <InvitationActivation
                    token={invitationToken(input)!}
                    client={mode === "client"}
                    username={preview.requested_username}
                  />
                ) : null}
              </>
            )}
            {mode === "client" && (
              <Button onClick={() => navigate("/login")}>
                {t("companyMembership.backToLogin")}
              </Button>
            )}
          </Space>
        </section>
      </div>
    </main>
  );
}
