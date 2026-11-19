import { useEffect, useState } from "react";
import { Alert, Button, Popconfirm, Space, Tag, Typography } from "antd";
import { useTranslation } from "react-i18next";
import {
  companyModelsApi as api,
  type KeyRemarkStatus,
} from "../../api/modules/companyModels";
import { copyText } from "../../utils/copyText";
import { apiErrorMessage } from "../../utils/apiError";

export default function KeyRemark({
  keyId,
  refreshKey,
}: {
  keyId: string;
  refreshKey?: unknown;
}) {
  const { t } = useTranslation();
  const [status, setStatus] = useState<KeyRemarkStatus | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    setStatus(null);
    setError("");
    setCopied(false);
    api
      .keyRemark(keyId)
      .then((value) => {
        if (active) setStatus(value);
      })
      .catch((err) => {
        if (active)
          setError(apiErrorMessage(err, t("companyModels.loadFailed"), t));
      });
    return () => {
      active = false;
    };
  }, [keyId, refreshKey, attempt, t]);
  return (
    <section aria-label={t("companyModels.remarkMatching")}>
      <p>{t("companyModels.remarkManualHint")}</p>
      {error && <Alert type="error" message={error} />}
      <Space wrap>
        <Button disabled={busy} onClick={() => setAttempt((n) => n + 1)}>
          {t("companyModels.refresh")}
        </Button>
        {status && (
          <>
            <Typography.Text code>{status.suggested_remark}</Typography.Text>
            <Button
              disabled={busy}
              onClick={async () => {
                if (await copyText(status.suggested_remark)) {
                  setCopied(true);
                  setError("");
                } else setError(t("companyModels.remarkCopyFailed"));
              }}
            >
              {t(
                copied
                  ? "companyModels.remarkCopied"
                  : "companyModels.remarkCopy",
              )}
            </Button>
            <Tag>
              {t(
                status.confirmed
                  ? "companyModels.remarkConfirmed"
                  : "companyModels.remarkUnconfirmed",
              )}
            </Tag>
            {!status.confirmed && (
              <Popconfirm
                title={t("companyModels.remarkConfirmPrompt")}
                onConfirm={async () => {
                  setBusy(true);
                  setError("");
                  try {
                    const {
                      account_id,
                      binding_id,
                      customer_name,
                      owner_username,
                    } = status;
                    await api.confirmKeyRemark(keyId, {
                      account_id,
                      binding_id,
                      customer_name,
                      owner_username,
                    });
                    setAttempt((n) => n + 1);
                  } catch (err) {
                    setError(
                      apiErrorMessage(err, t("companyModels.saveFailed"), t),
                    );
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                <Button loading={busy}>
                  {t("companyModels.remarkConfirm")}
                </Button>
              </Popconfirm>
            )}
          </>
        )}
      </Space>
    </section>
  );
}
