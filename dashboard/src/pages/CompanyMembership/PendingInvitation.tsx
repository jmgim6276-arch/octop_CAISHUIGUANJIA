import { useState } from "react";
import { Alert, Button, Checkbox, Popconfirm, Space } from "antd";
import { useTranslation } from "react-i18next";
import type { MembershipState } from "../../api/modules/companyMembership";
export default function PendingInvitation({
  invitation,
  busy,
  onResume,
  onCancel,
}: {
  invitation: NonNullable<MembershipState["pending_invitation"]>;
  busy: boolean;
  onResume: (archive: boolean, offline: boolean) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const [consent, setConsent] = useState(false);
  const [offline, setOffline] = useState(false);
  return (
    <Space direction="vertical">
      <Alert
        type="info"
        showIcon
        message={t("companyMembership.pendingInvitation", {
          name: invitation.customer_name,
          id: invitation.target_account_id,
        })}
      />
      <p>{t("companyMembership.resumeInvitationHint")}</p>
      <Checkbox
        checked={consent}
        disabled={busy}
        onChange={(e) => setConsent(e.target.checked)}
      >
        {t("companyMembership.resumeConsent")}
      </Checkbox>
      <Checkbox
        checked={offline}
        disabled={busy}
        onChange={(e) => setOffline(e.target.checked)}
      >
        {t("companyMembership.resumeOffline")}
      </Checkbox>
      <Space wrap>
        <Button
          disabled={busy || !consent}
          onClick={() => onResume(consent, offline)}
        >
          {t("companyMembership.resumeInvitation")}
        </Button>
        <Popconfirm
          title={t("companyMembership.cancelInvitationConfirm")}
          onConfirm={onCancel}
          disabled={busy}
        >
          <Button disabled={busy}>
            {t("companyMembership.cancelInvitation")}
          </Button>
        </Popconfirm>
      </Space>
    </Space>
  );
}
