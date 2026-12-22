import { lazy, Suspense, useCallback, useState } from "react";
import { Button, Modal, Spin } from "antd";
import { useParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { request, requestBlob } from "../../../api/request";
import { getDocKind } from "../../../utils/docKind";
import { isDesktopShell } from "../../../utils/desktopChrome";
import { saveBlobAsFile } from "../../../utils/saveBlobAsFile";
import { message } from "../../../utils/antdMessage";
import { fileTreeIcon } from "../../../utils/fileTreeIcon";
import type { ChatMessage } from "../hooks/useChat";
import styles from "./TurnDeliverables.module.less";

const DocumentPreview = lazy(
  () => import("../../../components/DocumentPreviewCore"),
);

export interface Entry {
  id: string;
  producer?: string;
  path: string;
  name: string;
  kind: "created" | "updated";
}

export function groupDeliverables(messages: ChatMessage[]): Entry[] {
  const grouped = new Map<string, Entry>();
  for (const message of messages) {
    const artifact = message.toolData?.artifact;
    if (
      !artifact ||
      typeof artifact !== "object" ||
      !("kxcz_deliverables" in artifact) ||
      !Array.isArray(artifact.kxcz_deliverables)
    )
      continue;
    for (const entry of artifact.kxcz_deliverables) {
      if (
        !entry ||
        !/^[a-f0-9]{64}$/.test(entry.id) ||
        typeof entry.path !== "string" ||
        typeof entry.name !== "string" ||
        !["created", "updated"].includes(entry.kind)
      )
        continue;
      const key = JSON.stringify([entry.producer ?? "", entry.path]);
      grouped.set(key, {
        ...entry,
        kind: grouped.get(key)?.kind ?? entry.kind,
      });
    }
  }
  return [...grouped.values()];
}

export default function TurnDeliverables({
  messages,
}: {
  messages: ChatMessage[];
}) {
  const { agentId, threadId } = useParams();
  return (
    <DeliveryFiles
      agentId={agentId}
      threadId={threadId}
      rows={groupDeliverables(messages)}
    />
  );
}

export function DeliveryFiles({
  agentId,
  threadId,
  rows,
  heading,
}: {
  agentId?: string;
  threadId?: string;
  rows: Entry[];
  heading?: React.ReactNode;
}) {
  const { t } = useTranslation();
  const base =
    agentId && threadId
      ? `/agents/${encodeURIComponent(agentId)}/threads/${encodeURIComponent(
          threadId,
        )}/deliverables`
      : "";
  const [preview, setPreview] = useState<Entry>();
  const [text, setText] = useState("");
  const fetchPreview = useCallback(
    (
      onProgress?: (loaded: number, total: number) => void,
      signal?: AbortSignal,
    ) => requestBlob(`${base}/${preview?.id}`, { signal }, onProgress),
    [base, preview?.id],
  );

  if (!base || !rows.length) return null;
  const created = rows.filter((entry) => entry.kind === "created").length;
  const error = () =>
    message.error(t("chat.fileUnavailable", "文件暂时无法打开，请重试"));
  const kind = preview && getDocKind(preview.name);
  return (
    <section className={styles.card}>
      <strong>
        {heading ??
          t("chat.turnDeliverables", {
            defaultValue:
              "本轮生成 {{created}} 个文件，更新 {{updated}} 个文件",
            created,
            updated: rows.length - created,
          })}
      </strong>
      <ul>
        {rows.map((entry) => {
          const url = `${base}/${entry.id}`;
          return (
            <li key={entry.id}>
              <span className={styles.name}>
                {fileTreeIcon(entry.name, 16)}
                <span title={entry.name}>{entry.name}</span>
              </span>
              <small>
                {entry.kind === "created"
                  ? t("chat.createdFile", "新建")
                  : t("chat.updatedFile", "更新")}
              </small>
              <span className={styles.actions}>
                {isDesktopShell() && (
                  <Button
                    size="small"
                    onClick={() =>
                      void request(url + "/open", { method: "POST" }).catch(
                        error,
                      )
                    }
                  >
                    {t("chat.openNativeFile", "用本机应用打开")}
                  </Button>
                )}
                {(getDocKind(entry.name) ||
                  /\.(md|txt|csv|json)$/i.test(entry.name)) && (
                  <Button
                    size="small"
                    onClick={async () => {
                      try {
                        if (!getDocKind(entry.name))
                          setText(await (await requestBlob(url)).text());
                        setPreview(entry);
                      } catch {
                        error();
                      }
                    }}
                  >
                    {t("chat.previewFile", "预览")}
                  </Button>
                )}
                <Button
                  size="small"
                  onClick={() =>
                    void requestBlob(url)
                      .then((blob) => saveBlobAsFile(blob, entry.name))
                      .catch(error)
                  }
                >
                  {t("chat.downloadFile", "下载")}
                </Button>
              </span>
            </li>
          );
        })}
      </ul>
      <Modal
        open={!!preview}
        title={preview?.name}
        footer={null}
        width="min(900px, 95vw)"
        onCancel={() => setPreview(undefined)}
      >
        {preview &&
          (kind ? (
            <Suspense fallback={<Spin />}>
              <DocumentPreview
                kind={kind}
                filename={preview.name}
                fetchBlob={fetchPreview}
              />
            </Suspense>
          ) : (
            <pre className={styles.preview}>{text}</pre>
          ))}
      </Modal>
    </section>
  );
}
