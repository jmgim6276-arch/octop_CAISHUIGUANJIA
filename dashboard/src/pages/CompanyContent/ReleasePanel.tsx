import { useState } from "react";
import {
  Alert,
  Button,
  Collapse,
  Empty,
  Input,
  Modal,
  Popconfirm,
  Tag,
} from "antd";
import { useTranslation } from "react-i18next";
import {
  companyContentApi as api,
  type ContentDetail,
  type ContentOverview,
  type ContentPreview,
} from "../../api/modules/companyContent";
import { contentError } from "./contentError";
import ContentChangeList from "../SkillPackages/ContentChangeList";
import { formatServerDateTime } from "../../utils/formatMessageTime";
import { useServerTimezone } from "../../hooks/useServerTimezone";
import styles from "./index.module.less";

export function PublishPreview({
  draft,
  preview,
  onClose,
  onPublished,
}: {
  draft: ContentDetail;
  preview: ContentPreview;
  onClose: () => void;
  onPublished: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const publish = async () => {
    setBusy(true);
    setError("");
    try {
      await api.publish(draft, notes.trim());
      await onPublished();
      onClose();
    } catch (err) {
      setError(contentError(err, t("companyContent.publishFailed"), t));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal
      title={t("companyContent.previewTitle", { version: preview.version })}
      open
      onCancel={busy ? undefined : onClose}
      closable={!busy}
      maskClosable={!busy}
      keyboard={!busy}
      width={680}
      footer={
        <Button
          type="primary"
          loading={busy}
          disabled={!notes.trim()}
          onClick={() => void publish()}
        >
          {t("companyContent.publishTest")}
        </Button>
      }
    >
      <p>
        {t("companyContent.compare", {
          version: preview.previous_version || t("companyContent.firstRelease"),
        })}
      </p>
      <p>
        {t("companyContent.counts", {
          skills: preview.skills,
          packages: preview.packages,
          experts: preview.experts,
        })}
      </p>
      {preview.items && <ContentChangeList items={preview.items} />}
      <Collapse
        items={["added", "changed", "removed"].map((key) => {
          const files = preview[key as "added" | "changed" | "removed"];
          return {
            key,
            label: `${t(`companyContent.${key}`)} · ${files.length}`,
            children: (
              <ul className={styles.fileList}>
                {files.slice(0, 100).map((p) => (
                  <li key={p}>{p}</li>
                ))}
                {files.length > 100 && (
                  <li>
                    {t("companyContent.moreFiles", {
                      count: files.length - 100,
                    })}
                  </li>
                )}
              </ul>
            ),
          };
        })}
      />
      {preview.metadata_changed && <p>{t("companyContent.metadataChanged")}</p>}
      <label className={styles.fieldLabel} htmlFor="release-notes">
        {t("companyContent.notes")}
      </label>
      <Input.TextArea
        id="release-notes"
        aria-required="true"
        aria-describedby="release-notes-hint"
        value={notes}
        onChange={(e) => setNotes(e.target.value)}
        maxLength={4000}
        rows={3}
        disabled={busy}
      />
      <p id="release-notes-hint" className={styles.muted}>
        {t("companyContent.notesHint")}
      </p>
      <p className={styles.muted}>{t("companyContent.testHint")}</p>
      {error && <Alert type="error" showIcon message={error} />}
    </Modal>
  );
}

export default function ReleasePanel({
  overview,
  receipts,
  refresh,
}: {
  overview: ContentOverview;
  receipts: boolean;
  refresh: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const zone = useServerTimezone();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [pilot, setPilot] = useState<{
    version: string;
    ids: string;
    sequence: number;
  } | null>(null);
  const transition = async (
    version: string,
    action: "promote" | "withdraw" | "restore",
  ) => {
    setBusy(true);
    setError("");
    try {
      await api.transition(version, action);
      await refresh();
    } catch (err) {
      setError(contentError(err, t("companyContent.saveFailed"), t));
    } finally {
      setBusy(false);
    }
  };
  const date = (n: number) => formatServerDateTime(n, zone);
  const releases = [...overview.releases].sort(
    (a, b) => b.created_at - a.created_at,
  );
  return (
    <section className={styles.history}>
      <p className={styles.muted}>
        {t(
          receipts
            ? "companyContent.receiptsHint"
            : "companyContent.releaseHint",
        )}
      </p>
      {error && <Alert type="error" message={error} showIcon />}
      <Modal
        title="编辑公司内容试点名单"
        open={!!pilot}
        onCancel={() => setPilot(null)}
        confirmLoading={busy}
        onOk={async () => {
          if (!pilot) return;
          setBusy(true);
          setError("");
          try {
            await api.pilot(
              pilot.version,
              pilot.ids
                .trim()
                .split(/[,，\s]+/)
                .filter(Boolean),
              pilot.sequence,
            );
            setPilot(null);
            await refresh();
          } catch (err) {
            setPilot(null);
            setError(contentError(err, t("companyContent.saveFailed"), t));
          } finally {
            setBusy(false);
          }
        }}
      >
        <p>
          版本 {pilot?.version}
          。每行填写一个完整客户编号。清空将停止试点，全量版本保持不变。
        </p>
        <Input.TextArea
          aria-label="试点客户编号"
          value={pilot?.ids}
          onChange={(e) => pilot && setPilot({ ...pilot, ids: e.target.value })}
        />
      </Modal>
      {receipts ? (
        overview.receipts.length ? (
          [...overview.receipts]
            .sort((a, b) => b.updated_at - a.updated_at)
            .map((r) => (
              <div
                className={styles.historyRow}
                key={`${r.account_id}:${r.member_id}:${r.session_id}`}
              >
                <div>
                  <strong>{r.account_name || r.account_id}</strong>
                  <p className={styles.muted}>
                    {r.username} ·{" "}
                    {r.device_name || t("companyContent.unnamedDevice")}
                  </p>
                </div>
                <div>
                  <span>{r.version}</span>
                  <Tag>{t(`companyContent.status_${r.status}`)}</Tag>
                  <p className={styles.muted}>{date(r.updated_at)}</p>
                  {r.error_code && (
                    <p>{t(`companyContent.error_${r.error_code}`)}</p>
                  )}
                </div>
              </div>
            ))
        ) : (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={t("companyContent.noReceipts")}
          />
        )
      ) : releases.length ? (
        releases.map((r) => (
          <div className={styles.historyRow} key={r.version}>
            <div className={styles.releaseInfo}>
              <strong>{r.version}</strong>{" "}
              <Tag>{t(`companyContent.status_${r.status}`)}</Tag>
              {overview.channels.stable === r.version && (
                <Tag>{t("companyContent.currentStable")}</Tag>
              )}
              <p>{r.notes}</p>
              <p className={styles.muted}>{date(r.created_at)}</p>
            </div>
            <div className={styles.actions}>
              {r.status === "test" && (
                <Button
                  disabled={busy}
                  onClick={() =>
                    setPilot({
                      version: r.version,
                      ids: (overview.pilots?.[r.version] ?? []).join("\n"),
                      sequence: overview.sequence,
                    })
                  }
                >
                  试点名单（{overview.pilots?.[r.version]?.length ?? 0}）
                </Button>
              )}
              {(r.status === "withdrawn"
                ? ["restore" as const]
                : [
                    ...(overview.channels.stable !== r.version
                      ? ["promote" as const]
                      : []),
                    "withdraw" as const,
                  ]
              ).map((action) => (
                <Popconfirm
                  key={action}
                  title={t(`companyContent.${action}Confirm`, {
                    version: r.version,
                  })}
                  onConfirm={() => transition(r.version, action)}
                >
                  <Button danger={action === "withdraw"} disabled={busy}>
                    {t(`companyContent.${action}`)}
                  </Button>
                </Popconfirm>
              ))}
            </div>
          </div>
        ))
      ) : (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={t("companyContent.noReleases")}
        />
      )}
    </section>
  );
}
