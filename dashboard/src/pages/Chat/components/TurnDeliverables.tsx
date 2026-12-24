import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { Button, Modal, Spin } from "antd";
import { useParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { request, requestBlob } from "../../../api/request";
import { getDocKind } from "../../../utils/docKind";
import { isDesktopShell } from "../../../utils/desktopChrome";
import { isInAppBrowser } from "../../../utils/inAppBrowser";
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

function ReadingEdition({
  url,
  name,
  onClose,
}: {
  url: string;
  name: string;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const label = t("chat.readingEdition", "阅读版");
  const title = name + " · " + label;
  const [reading, setReading] = useState<{ blob: Blob; html: string } | null>();
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    void requestBlob(url, { signal, redirect: "error" })
      .then(async (blob) => {
        // A login page or SPA fallback can also be a successful HTTP 200.
        if (!/^text\/html(?:;|$)/i.test(blob.type)) throw new Error("Not HTML");
        const html = await blob.text();
        if (
          !html
            .slice(0, 4096)
            .includes('<meta name="kxcz-reading" content="1">') ||
          /<script\b/i.test(html)
        )
          throw new Error("Invalid reading edition");
        if (!signal.aborted) setReading({ blob, html });
      })
      .catch(() => {
        if (!signal.aborted) setReading(null);
      });
    return () => controller.abort();
  }, [url]);

  const download = async () => {
    if (!reading) return;
    setSaving(true);
    try {
      const stem = name.replace(/\.[^.]+$/, "");
      await saveBlobAsFile(reading.blob, stem + "-" + label + ".html");
    } catch {
      message.error(t("chat.readingSaveFailed", "阅读版下载失败，请重试"));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open
      centered
      title={<span className={styles.readingTitle}>{title}</span>}
      onCancel={onClose}
      width="min(1056px, 96vw)"
      footer={
        reading && isInAppBrowser() && !isDesktopShell() ? (
          t("chat.readingBrowserHint", "请用系统浏览器登录后下载 HTML 阅读版")
        ) : reading ? (
          <Button type="primary" onClick={download} loading={saving}>
            {t("chat.downloadReading", "下载 HTML")}
          </Button>
        ) : null
      }
    >
      {reading ? (
        <iframe
          title={title}
          className={styles.reading}
          sandbox=""
          referrerPolicy="no-referrer"
          srcDoc={reading.html}
        />
      ) : reading === null ? (
        <p role="alert">
          {t("chat.readingUnavailable", "阅读版暂时无法打开，请重试或下载原件")}
        </p>
      ) : (
        <div className={styles.readingLoading} role="status">
          <Spin />
          {t("chat.readingLoading", "正在打开阅读版")}
        </div>
      )}
    </Modal>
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
  const [readingUrl, setReadingUrl] = useState("");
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
  const reading = rows.find(
    (row) => readingUrl === `${base}/${row.id}/reading`,
  );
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
                <Button
                  size="small"
                  type="primary"
                  onClick={() => setReadingUrl(url + "/reading")}
                >
                  {t("chat.readingEdition", "阅读版")}
                </Button>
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
      {reading && (
        <ReadingEdition
          key={readingUrl}
          url={readingUrl}
          name={reading.name}
          onClose={() => setReadingUrl("")}
        />
      )}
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
