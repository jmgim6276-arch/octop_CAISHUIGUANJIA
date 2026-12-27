import { useState } from "react";
import { Alert, Descriptions, Modal } from "antd";
import { useTranslation } from "react-i18next";
import { Link, useNavigate } from "react-router-dom";
import { authApi } from "../../api/modules/auth";
import type { HostAction } from "../../api/modules/taxAdvisor";
import { clearAuthToken } from "../../api/request";
import CompanyProgramUpdatePanel from "../../components/CompanyProgramUpdate";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import { applyGuestLocale } from "../../utils/locale";

export type HostDialogKind = Exclude<HostAction, "refresh">;

// No URL or arbitrary command comes from the native process. In particular,
// opening updates here never grants permission to apply an installer.
export function HostDialog({
  kind,
  onClose,
}: {
  kind: HostDialogKind;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const user = useCurrentUser();
  const navigate = useNavigate();
  const [leaving, setLeaving] = useState(false);
  const client = user?.company_auth_mode === "client";
  async function logout() {
    if (leaving) return;
    setLeaving(true);
    await authApi.logout();
    clearAuthToken();
    await applyGuestLocale();
    navigate("/login", { replace: true });
  }

  if (kind === "logout") {
    return (
      <Modal
        open
        title={t("auth.logout")}
        okText={t("auth.logout")}
        okButtonProps={{ danger: true }}
        cancelText={t("common.cancel")}
        cancelButtonProps={{ disabled: leaving }}
        onCancel={onClose}
        onOk={logout}
        confirmLoading={leaving}
        closable={!leaving}
        maskClosable={false}
        keyboard={!leaving}
      >
        {t("taxDesk.hostLogoutConfirm")}
      </Modal>
    );
  }
  return (
    <Modal
      open
      title={t(
        kind === "account" ? "account.myAccount" : "programUpdates.title",
      )}
      footer={null}
      onCancel={onClose}
    >
      {kind === "account" ? (
        <>
          <Descriptions
            column={1}
            size="small"
            styles={{ content: { overflowWrap: "anywhere" } }}
          >
            <Descriptions.Item label={t("account.username")}>
              {user?.username || "—"}
            </Descriptions.Item>
            <Descriptions.Item label={t("account.displayName")}>
              {user?.display_name || user?.username || "—"}
            </Descriptions.Item>
          </Descriptions>
          {client && (
            <Link to="/company-membership">
              {t("companyMembership.myMembership")}
            </Link>
          )}
        </>
      ) : client ? (
        <CompanyProgramUpdatePanel checkOnly />
      ) : (
        <Alert
          type="info"
          showIcon
          message={t("taxDesk.hostUpdatesUnavailable")}
        />
      )}
    </Modal>
  );
}
