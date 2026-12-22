import { useState } from "react";
import { Alert, Button } from "antd";
import { useTranslation } from "react-i18next";
import {
  companyModelsApi,
  type AccountModelStatus,
} from "../../api/modules/companyModels";
import { useServerTimezone } from "../../hooks/useServerTimezone";
import { formatServerDateTime } from "../../utils/formatMessageTime";
import styles from "./CustomerUsage.module.less";

export function UsageSummary({ status }: { status: AccountModelStatus }) {
  const { t } = useTranslation();
  const zone = useServerTimezone();
  const usage = status.reported_usage;
  if (!status.grant || !usage) return <p>{t("companyModels.noUsageData")}</p>;
  const allowance = status.grant.token_allowance;
  const remaining = Math.max(0, allowance - usage.tokens);
  const members = new Map<string, typeof usage.details>();
  for (const row of usage.details) {
    const list = members.get(row.member_id) ?? [];
    list.push(row);
    members.set(row.member_id, list);
  }
  return (
    <section
      className={styles.summary}
      aria-label={t("companyModels.softwareUsage")}
    >
      <strong>{t("companyModels.softwareUsage")}</strong>
      <dl>
        <div>
          <dt>{t("companyModels.reportedTotal")}</dt>
          <dd>{usage.tokens.toLocaleString()}</dd>
        </div>
        <div>
          <dt>{t("companyModels.grantedTotal")}</dt>
          <dd>{allowance.toLocaleString()}</dd>
        </div>
        <div>
          <dt>{t("companyModels.estimatedRemaining")}</dt>
          <dd>
            {usage.untracked || usage.overdue
              ? "—"
              : remaining.toLocaleString()}
          </dd>
        </div>
      </dl>
      {remaining <= allowance * 0.1 && allowance > 0 && (
        <Alert
          type="warning"
          showIcon
          message={t(
            remaining
              ? "companyModels.lowAllowance"
              : "companyModels.usedAllowance",
          )}
        />
      )}
      {!!usage.untracked && (
        <Alert
          type="warning"
          showIcon
          message={t("companyModels.usageGaps", { count: usage.untracked })}
        />
      )}
      {!!usage.overdue && (
        <Alert
          type="warning"
          showIcon
          message={t("companyModels.usageOverdue", { count: usage.overdue })}
        />
      )}
      <p>
        {usage.synced_at
          ? t("companyModels.lastUpload", {
              date: formatServerDateTime(usage.synced_at, zone),
            })
          : t("companyModels.noUsageData")}
        {usage.pending > 0 &&
          " · " + t("companyModels.openReceipts", { count: usage.pending })}
      </p>
      {[...members].map(([id, rows]) => (
        <details key={id}>
          <summary>
            <strong>{rows[0].username}</strong> ·{" "}
            {rows
              .reduce((total, r) => total + r.input_tokens + r.output_tokens, 0)
              .toLocaleString()}{" "}
            Token
          </summary>
          {rows.map((r) => (
            <p key={JSON.stringify([r.key_id, r.model, r.expert])}>
              {r.expert || t("companyModels.unspecifiedExpert")} · {r.model} ·
              Key ID {r.key_id}
              <br />
              {t("companyModels.callBreakdown", {
                count: r.calls,
                input: r.input_tokens.toLocaleString(),
                output: r.output_tokens.toLocaleString(),
                date: formatServerDateTime(r.last_call, zone),
              })}
            </p>
          ))}
        </details>
      ))}
    </section>
  );
}

export function CustomerUsage({ accountId }: { accountId: string }) {
  const { t } = useTranslation();
  const [status, setStatus] = useState<AccountModelStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const load = async () => {
    setBusy(true);
    setFailed(false);
    try {
      const result = await companyModelsApi.account(accountId);
      if (result.account_id !== accountId) throw new Error();
      setStatus(result);
    } catch {
      setStatus(null);
      setFailed(true);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div>
      <Button type="link" loading={busy} onClick={() => void load()}>
        {t(status ? "companyModels.reloadUsage" : "companyModels.showUsage")}
      </Button>
      {failed && <Alert type="error" message={t("companyModels.loadFailed")} />}
      {status && status.account_id === accountId && (
        <UsageSummary status={status} />
      )}
    </div>
  );
}
