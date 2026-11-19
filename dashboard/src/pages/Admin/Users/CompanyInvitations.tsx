import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  Button,
  Form,
  Input,
  List,
  Popconfirm,
  Radio,
  Space,
  Tag,
  Typography,
} from "antd";
import { useTranslation } from "react-i18next";
import {
  companyMembershipApi,
  type CreatedInvitation,
  type ManagedInvitation,
} from "../../../api/modules/companyMembership";
import { apiErrorMessage } from "../../../utils/apiError";
import { formatServerDateTime } from "../../../utils/formatMessageTime";
import { useServerTimezone } from "../../../hooks/useServerTimezone";

export default function CompanyInvitations() {
  const { t } = useTranslation();
  const zone = useServerTimezone();
  const [form] = Form.useForm<{ phone: string; username?: string }>();
  const [kind, setKind] = useState<"invite" | "create">("invite");
  const [opened, setOpened] = useState(false);
  const [items, setItems] = useState<ManagedInvitation[]>([]);
  const [created, setCreated] = useState<CreatedInvitation | null>(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  const generation = useRef(0);
  const mutation = useRef(false);
  const invalidate = useCallback(() => {
    generation.current++;
  }, []);
  const load = useCallback(async () => {
    const current = ++generation.current;
    setLoading(true);
    try {
      const result = await companyMembershipApi.invitations();
      if (current === generation.current) setItems(result.invitations);
    } catch (err) {
      if (current === generation.current) {
        setItems([]);
        setError(apiErrorMessage(err, t("companyAccounts.loadFailed"), t));
      }
    } finally {
      if (current === generation.current) setLoading(false);
    }
  }, [t]);
  useEffect(() => {
    void load();
    return invalidate;
  }, [load, invalidate]);
  const create = async (values: { phone: string; username?: string }) => {
    if (mutation.current) return;
    mutation.current = true;
    setBusy(true);
    setError("");
    setCopied(false);
    try {
      const result = await companyMembershipApi.invite(
        values.phone.trim(),
        kind === "create" ? values.username?.trim() : undefined,
      );
      setCreated(result);
      setOpened(false);
      form.resetFields();
      await load();
    } catch (err) {
      setError(apiErrorMessage(err, t("companyAccounts.saveFailed"), t));
    } finally {
      setBusy(false);
      mutation.current = false;
    }
  };
  const revoke = async (id: string) => {
    if (mutation.current) return;
    mutation.current = true;
    setBusy(true);
    setError("");
    try {
      await companyMembershipApi.revoke(id);
      if (created?.invite_id === id) setCreated(null);
      await load();
    } catch (err) {
      setError(apiErrorMessage(err, t("companyAccounts.saveFailed"), t));
    } finally {
      setBusy(false);
      mutation.current = false;
    }
  };
  const copy = async () => {
    if (!created?.invitation_url) return;
    try {
      await navigator.clipboard.writeText(created.invitation_url);
      setCopied(true);
    } catch {
      setError(t("companyMembership.copyFailed"));
    }
  };
  return (
    <section aria-label={t("companyMembership.invitations")}>
      <Space
        direction="vertical"
        size="middle"
        style={{ width: "100%", minWidth: 0 }}
      >
        <Typography.Title level={3}>
          {t("companyMembership.invitations")}
        </Typography.Title>
        <p>{t("companyMembership.invitationHint")}</p>
        {error && <Alert type="error" showIcon message={error} />}
        <Space wrap>
          <Button
            type="primary"
            disabled={busy || opened}
            onClick={() => {
              setOpened(true);
              setError("");
            }}
          >
            {t("companyMembership.newInvitation")}
          </Button>
          <Button
            disabled={busy}
            loading={loading}
            onClick={() => {
              setError("");
              void load();
            }}
          >
            {t("companyAccounts.refresh")}
          </Button>
        </Space>
        {opened && (
          <Form
            form={form}
            layout="vertical"
            onFinish={create}
            disabled={busy}
            style={{ maxWidth: 520 }}
          >
            <Form.Item label={t("companyMembership.invitationKind")}>
              <Radio.Group
                value={kind}
                onChange={(event) => setKind(event.target.value)}
              >
                <Space direction="vertical">
                  <Radio value="invite">
                    {t("companyMembership.invitePersonal")}
                  </Radio>
                  <Radio value="create">
                    {t("companyMembership.createManaged")}
                  </Radio>
                </Space>
              </Radio.Group>
            </Form.Item>
            <p>
              {t(
                kind === "invite"
                  ? "companyMembership.personalInvitationHint"
                  : "companyMembership.managedInvitationHint",
              )}
            </p>
            <Form.Item
              name="phone"
              label={t("companyMembership.phone")}
              rules={[
                { required: true },
                {
                  pattern: /^1[3-9]\d{9}$/,
                  message: t("companyMembership.phoneInvalid"),
                },
              ]}
            >
              <Input inputMode="tel" autoComplete="tel" maxLength={11} />
            </Form.Item>
            {kind === "create" && (
              <Form.Item
                name="username"
                label={t("companyMembership.assignedUsername")}
                rules={[{ required: true, whitespace: true }]}
              >
                <Input maxLength={64} autoComplete="off" />
              </Form.Item>
            )}
            <Space wrap>
              <Button type="primary" htmlType="submit" loading={busy}>
                {t("companyMembership.generateInvitation")}
              </Button>
              <Button disabled={busy} onClick={() => setOpened(false)}>
                {t("companyMembership.cancel")}
              </Button>
            </Space>
          </Form>
        )}
        {created && (
          <Space direction="vertical" style={{ width: "100%" }}>
            <Alert
              type={created.invitation_url ? "success" : "warning"}
              showIcon
              message={t(
                created.invitation_url
                  ? "companyMembership.invitationCreated"
                  : "companyMembership.publicAddressRequired",
              )}
            />
            {created.invitation_url && (
              <>
                <label htmlFor="company-invitation-link">
                  {t("companyMembership.invitationLink")}
                </label>
                <Input.TextArea
                  id="company-invitation-link"
                  readOnly
                  value={created.invitation_url}
                  autoSize={{ minRows: 2, maxRows: 4 }}
                  onFocus={(event) => event.target.select()}
                />
                <Button onClick={() => void copy()}>
                  {t(
                    copied
                      ? "companyMembership.copied"
                      : "companyMembership.copyLink",
                  )}
                </Button>
              </>
            )}
            <span>
              {t("companyMembership.expires")}:{" "}
              {formatServerDateTime(created.expires_at, zone)}
            </span>
          </Space>
        )}
        <List
          loading={loading}
          dataSource={items}
          locale={{ emptyText: t("companyMembership.noInvitations") }}
          renderItem={(item) => (
            <List.Item>
              <Space
                direction="vertical"
                style={{ width: "100%", overflowWrap: "anywhere" }}
              >
                <Space wrap>
                  <strong>
                    {item.accepted_username ||
                      item.requested_username ||
                      item.invite_id}
                  </strong>
                  <Tag>{t(`companyMembership.invitation_${item.state}`)}</Tag>
                </Space>
                <span>
                  {t("companyMembership.invitedBy")}: {item.inviter_username} ·{" "}
                  {t("companyMembership.expires")}:{" "}
                  {formatServerDateTime(item.expires_at, zone)}
                </span>
                {(item.state === "invited" || item.state === "accepted") && (
                  <Popconfirm
                    title={t("companyMembership.revokeConfirm")}
                    onConfirm={() => revoke(item.invite_id)}
                  >
                    <Button danger disabled={busy || loading}>
                      {t("companyMembership.revoke")}
                    </Button>
                  </Popconfirm>
                )}
              </Space>
            </List.Item>
          )}
        />
      </Space>
    </section>
  );
}
