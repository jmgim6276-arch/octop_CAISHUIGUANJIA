import { useState } from "react";
import { ChevronDown, ShieldAlert } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Dropdown } from "antd";
import type { HitlActionRequest } from "../../../api/types/hitl";
import { useToolDisplayNames } from "../hooks/toolDisplayNames";
import { canSubmitHitl } from "../utils/pendingHitl";
import type { HitlRequestResolution } from "../hooks/sseHelpers";
import type { HitlDecisionHandler } from "../utils/hitlSessionPolicy";
import {
  summarizeHitlAction,
  type HitlTranslate,
} from "../utils/summarizeHitlAction";
import styles from "./HitlApprovalCard.module.less";

export interface HitlApprovalCardProps {
  actions: HitlActionRequest[];
  status: "pending" | "approved" | "rejected";
  submitting?: boolean;
  submissionError?: string;
  resolution?: HitlRequestResolution;
  onDecision?: HitlDecisionHandler;
  pendingId?: string;
  /** Team member who asked for this approval. */
  speakerName?: string;
}

function uniqueToolNames(actions: HitlActionRequest[]): string[] {
  return [
    ...new Set(
      actions
        .map((action) => action.name.trim())
        .filter((name) => name.length > 0),
    ),
  ];
}

export default function HitlApprovalCard({
  actions,
  status,
  submitting,
  submissionError,
  resolution,
  onDecision,
  pendingId,
  speakerName,
}: HitlApprovalCardProps) {
  const { t } = useTranslation();
  const toolLabelOf = useToolDisplayNames();
  const important = actions.some((action) => action.requires_confirmation);
  const separate = important && actions.length > 1;
  const [review, setReview] = useState<{ id?: string; selected: number[] }>({
    selected: [],
  });
  const selected = review.id === pendingId ? review.selected : [];
  const reject = () => ({
    type: "reject",
    message: t("chat.hitl.rejected", "Rejected by user"),
  });
  const interactive =
    status === "pending" &&
    Boolean(onDecision) &&
    !submitting &&
    canSubmitHitl(submissionError);
  const emit = (
    decisions: Array<{ type: string; message?: string }>,
    policy?: Parameters<NonNullable<HitlDecisionHandler>>[1],
  ) => {
    if (pendingId) onDecision?.(decisions, policy, pendingId);
    else if (policy) onDecision?.(decisions, policy);
    else onDecision?.(decisions);
  };
  const toolNames = uniqueToolNames(actions);
  const allowToolsLabel =
    toolNames.length > 1
      ? t("chat.hitl.allowTools", "Allow these tools for this chat")
      : t("chat.hitl.allowTool", "Allow this tool for this chat");

  const resolvedLabel =
    resolution === "partial"
      ? t("chat.hitl.partial", "Only selected actions were approved")
      : status === "rejected"
      ? t("chat.hitl.rejectedLabel", "Rejected")
      : resolution === "allow_all"
      ? t("chat.hitl.allowedAll", "Allowed all for this chat")
      : resolution === "allow_tool"
      ? toolNames.length > 1
        ? t("chat.hitl.allowedTools", "Allowed these tools for this chat")
        : t("chat.hitl.allowedTool", "Allowed this tool for this chat")
      : t("chat.hitl.approved", "Approved");

  return (
    <div className={styles.card} role="status">
      <div className={styles.titleRow}>
        <span className={styles.iconWrap} aria-hidden="true">
          <ShieldAlert size={18} strokeWidth={2} />
        </span>
        <div className={styles.title}>
          {important
            ? t("chat.hitl.important", "Review before continuing")
            : t("chat.hitl.title", "Confirm this action")}
        </div>
      </div>
      {speakerName ? (
        <p className={styles.member}>
          {t("chat.hitl.memberRequest", {
            name: speakerName,
            defaultValue: "{{name}} is asking to run this",
          })}
        </p>
      ) : null}
      {actions.map((action, idx) => {
        const view = summarizeHitlAction(
          action.name,
          action.args,
          t as HitlTranslate,
          toolLabelOf(action.name),
          action.description,
        );
        return (
          <div key={`${action.name}-${idx}`} className={styles.action}>
            <div className={styles.toolName}>{view.toolLabel}</div>
            {action.requires_confirmation && action.description ? (
              <p className={styles.summary}>{action.description}</p>
            ) : view.summary && view.summary !== view.toolLabel ? (
              <p className={styles.summary}>{view.summary}</p>
            ) : null}
            {separate && interactive ? (
              <label className={styles.actionConsent}>
                <input
                  type="checkbox"
                  checked={selected.includes(idx)}
                  onChange={(event) =>
                    setReview({
                      id: pendingId,
                      selected: event.target.checked
                        ? [...selected, idx]
                        : selected.filter((i) => i !== idx),
                    })
                  }
                />
                {t("chat.hitl.selectOnce", "Allow this action once")}
              </label>
            ) : null}
            {view.rows.length > 0 ? (
              <dl className={styles.rows}>
                {view.rows.map((row, rowIdx) => (
                  <div key={`${row.label}-${rowIdx}`} className={styles.row}>
                    <dt>{row.label}</dt>
                    <dd className={row.mono ? styles.mono : undefined}>
                      {row.value}
                    </dd>
                  </div>
                ))}
              </dl>
            ) : null}
          </div>
        );
      })}
      {submitting && (
        <p className={styles.summary}>{t("chat.hitl.submitting")}</p>
      )}
      {submissionError && (
        <p role="alert" className={styles.summary}>
          {t(submissionError)}
        </p>
      )}
      {interactive ? (
        <div className={styles.actions}>
          <button
            type="button"
            className={`${styles.actionButton} ${styles.primaryAction}`}
            disabled={
              (separate && selected.length === 0) || (important && !pendingId)
            }
            onClick={() =>
              emit(
                actions.map((_, i) =>
                  !separate || selected.includes(i)
                    ? { type: "approve" }
                    : reject(),
                ),
              )
            }
          >
            {separate
              ? t("chat.hitl.selectedOnly", "Only run selected actions")
              : important
              ? t("chat.hitl.confirmOnce", "Confirm once and continue")
              : t("chat.hitl.approve", "Approve")}
          </button>
          {!important && (
            <Dropdown
              trigger={["click"]}
              menu={{
                items: [
                  { key: "allow_tools", label: allowToolsLabel },
                  {
                    key: "allow_all",
                    label: t("chat.hitl.allowAll", "Allow all for this chat"),
                  },
                ],
                onClick: ({ key }) => {
                  if (key === "allow_all") {
                    emit(
                      actions.map(() => ({ type: "approve" })),
                      {
                        mode: "allow_all",
                      },
                    );
                    return;
                  }
                  emit(
                    actions.map(() => ({ type: "approve" })),
                    {
                      mode: "allow_tools",
                      tools: toolNames,
                    },
                  );
                },
              }}
            >
              <button
                type="button"
                className={`${styles.actionButton} ${styles.secondaryAction}`}
              >
                {t("chat.hitl.allowMenu", "Allow")}
                <ChevronDown size={14} />
              </button>
            </Dropdown>
          )}
          <button
            type="button"
            className={`${styles.actionButton} ${styles.dangerAction}`}
            onClick={() => emit(actions.map(reject))}
          >
            {separate
              ? t("chat.hitl.rejectAll", "Reject all")
              : t("chat.hitl.reject", "Reject")}
          </button>
        </div>
      ) : status !== "pending" ? (
        <div
          className={`${styles.resolved} ${
            status === "approved" ? styles.approved : styles.rejected
          }`}
        >
          {resolvedLabel}
        </div>
      ) : null}
    </div>
  );
}
