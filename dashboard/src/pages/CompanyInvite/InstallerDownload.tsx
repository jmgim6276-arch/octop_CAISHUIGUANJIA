import { Button, Space, Typography } from "antd";
import { useTranslation } from "react-i18next";

export default function InstallerDownload({ token }: { token: string }) {
  const { t } = useTranslation();
  const link = `${
    window.location.origin
  }/company-invite#token=${encodeURIComponent(token)}`;
  return (
    <section aria-label={t("companyMembership.downloadInstaller")}>
      <Typography.Paragraph>
        {t("companyMembership.installerContinueHint")}
      </Typography.Paragraph>
      <Typography.Paragraph copyable={{ text: link }}>
        {t("companyMembership.copyInvitationForClient")}
      </Typography.Paragraph>
      {/* Native form submission streams the installer without a large in-memory
          Blob. The invitation is a POST body, never a download URL or filename. */}
      <form
        action="/api/company-auth/invitation/installer"
        method="post"
        target="_self"
        rel="noopener noreferrer"
      >
        <input type="hidden" name="token" value={token} />
        <Space wrap>
          <Button
            type="primary"
            htmlType="submit"
            name="platform"
            value="windows-amd64"
          >
            {t("companyMembership.downloadWindows64")}
          </Button>
          <Button htmlType="submit" name="platform" value="windows-arm64">
            {t("companyMembership.downloadWindowsArm")}
          </Button>
        </Space>
      </form>
    </section>
  );
}
