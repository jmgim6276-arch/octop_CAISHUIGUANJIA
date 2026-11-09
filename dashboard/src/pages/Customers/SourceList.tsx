import { Button, Empty, Modal, Popconfirm, Space, Tag } from "antd";
import { FileText, MessageSquare, Download, ExternalLink } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { customersApi, type ArchiveItem } from "../../api/modules/customers";
import { message } from "../../utils/antdMessage";
import styles from "./index.module.less";

export default function SourceList({
  rows,
  customerId,
  onAssign,
  onRefresh,
}: {
  rows: ArchiveItem[];
  customerId?: string;
  onAssign: (row: ArchiveItem) => void;
  onRefresh: () => void;
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const act = async (operation: () => Promise<unknown>) => {
    try {
      await operation();
      onRefresh();
    } catch (e) {
      message.error(String(e));
    }
  };
  const openFile = async (row: ArchiveItem, download = false) => {
    try {
      const blob = await customersApi.file(row.id);
      const safePreview =
        /\.(pdf|png|jpe?g|gif|webp|bmp|txt|md|csv|json)$/i.test(row.filename);
      const content = /\.(txt|md|csv|json)$/i.test(row.filename)
        ? new Blob([blob], { type: "text/plain;charset=utf-8" })
        : blob;
      const url = URL.createObjectURL(content);
      const a = document.createElement("a");
      a.href = url;
      if (download || !safePreview) a.download = row.filename;
      else {
        a.target = "_blank";
        a.rel = "noopener";
      }
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (e) {
      message.error(String(e));
    }
  };
  if (!rows.length) return <Empty description={t("customers.noSources")} />;
  return (
    <div className={styles.sourceList}>
      {rows.map((row) => (
        <article className={styles.source} key={row.id} id={`source-${row.id}`}>
          <div className={styles.sourceHeading}>
            {row.kind === "message" ? (
              <MessageSquare size={17} />
            ) : (
              <FileText size={17} />
            )}
            <strong>{row.filename || t("customers.conversation")}</strong>
            <Tag>
              {t(`customers.states.${row.status}`, {
                defaultValue: row.status,
              })}
            </Tag>
            {row.shared && <Tag>{t("customers.shared")}</Tag>}
            {row.kind === "message" &&
              ["partial", "paused"].includes(row.source_status || "") && (
                <Tag color="warning">{t("customers.interrupted")}</Tag>
              )}
          </div>
          {row.coverage === "sampled" && (
            <p className={styles.muted}>{t("customers.sampled")}</p>
          )}
          {row.error && (
            <p className={styles.muted}>
              {t(`customers.errors.${row.error}`, {
                defaultValue: t("customers.analysisFailed"),
              })}
            </p>
          )}
          {row.text && (
            <pre className={styles.excerpt}>
              {row.text.length > 2400
                ? row.text.slice(0, 2400) + "…"
                : row.text}
            </pre>
          )}
          {row.text.length > 2400 && (
            <details>
              <summary>{t("customers.readFullExcerpt")}</summary>
              <pre className={styles.excerpt}>{row.text}</pre>
            </details>
          )}
          <Space wrap size={8}>
            {row.kind === "message" && (
              <Button
                size="small"
                onClick={() =>
                  void act(async () => {
                    const original = await customersApi.original(row.id);
                    Modal.info({
                      title: t("customers.sourceText"),
                      width: 720,
                      content: (
                        <pre className={styles.excerpt}>{original.text}</pre>
                      ),
                    });
                  })
                }
              >
                {t("customers.sourceText")}
              </Button>
            )}
            {row.blob && (
              <>
                <Button
                  size="small"
                  icon={<ExternalLink size={14} />}
                  onClick={() => void openFile(row)}
                >
                  {t("customers.openOriginal")}
                </Button>
                <Button
                  size="small"
                  aria-label={t("customers.download")}
                  icon={<Download size={14} />}
                  onClick={() => void openFile(row, true)}
                />
              </>
            )}
            {row.thread_id && row.source_available && (
              <Button
                size="small"
                onClick={() =>
                  navigate(`/chat/${row.agent_id}/${row.thread_id}`)
                }
              >
                {t("customers.originalConversation")}
              </Button>
            )}
            <Button size="small" onClick={() => onAssign(row)}>
              {t("customers.assign")}
            </Button>
            {!customerId && (
              <Button
                size="small"
                onClick={() => void act(() => customersApi.exclude(row.id))}
              >
                {t("customers.exclude")}
              </Button>
            )}
            <Popconfirm
              title={t("customers.recycleConfirm")}
              onConfirm={() =>
                act(() =>
                  customerId
                    ? customersApi.recycle("links", row.associations[0].id)
                    : customersApi.recycle("items", row.id),
                )
              }
            >
              <Button size="small" danger>
                {customerId ? t("customers.unlink") : t("customers.recycle")}
              </Button>
            </Popconfirm>
          </Space>
        </article>
      ))}
    </div>
  );
}
