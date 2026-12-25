import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { Button, Dropdown, Modal, Spin } from "antd";
import { Ellipsis } from "lucide-react";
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
import { deliveryEntries, type Entry } from "../utils/deliveryEntries";
import styles from "./TurnDeliverables.module.less";

export type { Entry };

const DocumentPreview = lazy(
  () => import("../../../components/DocumentPreviewCore"),
);

export function groupDeliverables(messages: ChatMessage[]): Entry[] {
  const grouped = new Map<string, Entry>();
  for (const message of messages) {
    const artifact = message.toolData?.artifact;
    const files =
      artifact &&
      typeof artifact === "object" &&
      "kxcz_deliverables" in artifact
        ? deliveryEntries(artifact.kxcz_deliverables)
        : [];
    for (const entry of [...files, ...(message.deliverables ?? [])]) {
      const key = JSON.stringify([entry.producer ?? "", entry.path]);
      grouped.set(key, {
        ...entry,
        kind: grouped.get(key)?.kind ?? entry.kind,
      });
    }
  }
  return [
    ...new Map(
      Array.from(grouped.values(), (entry) => [entry.id, entry]),
    ).values(),
  ];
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

async function loadReading(url: string, signal?: AbortSignal) {
  const blob = await requestBlob(url, { signal, redirect: "error" });
  // A login page or SPA fallback can also be a successful HTTP 200.
  if (!/^text\/html(?:;|$)/i.test(blob.type)) throw new Error("Not HTML");
  const html = await blob.text();
  if (
    !html.slice(0, 4096).includes('<meta name="kxcz-reading" content="1">') ||
    /<script\b/i.test(html)
  )
    throw new Error("Invalid reading edition");
  return { blob, html };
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
    void loadReading(url, signal)
      .then((data) => {
        if (!signal.aborted) setReading(data);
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
      const fileName = /\.docx$/i.test(name)
        ? stem + ".html"
        : stem + "-" + label + ".html";
      await saveBlobAsFile(reading.blob, fileName);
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

function WordActions({
  entry,
  url,
  read,
  preview,
}: {
  entry: Entry;
  url: string;
  read: () => void;
  preview: () => void;
}) {
  const { t } = useTranslation();
  const [saving, setSaving] = useState<"html" | "word">();
  const desktop = isDesktopShell();
  const download = async (kind: "html" | "word") => {
    if (saving) return;
    setSaving(kind);
    try {
      if (kind === "html") {
        const { blob } = await loadReading(url + "/reading");
        await saveBlobAsFile(blob, entry.name.replace(/\.docx$/i, ".html"));
      } else {
        const blob = await requestBlob(url, { redirect: "error" });
        if (/^text\/html(?:;|$)/i.test(blob.type))
          throw new Error("Unexpected HTML");
        await saveBlobAsFile(blob, entry.name);
      }
    } catch {
      message.error(t("chat.deliverySaveFailed", "文件下载失败，请重试"));
    } finally {
      setSaving(undefined);
    }
  };

  return (
    <>
      <Button size="small" type="primary" onClick={read}>
        {t("chat.readNow", "直接阅读")}
      </Button>
      {isInAppBrowser() && !desktop ? (
        <small>
          {t("chat.deliveryBrowserHint", "请用系统浏览器登录后下载文件")}
        </small>
      ) : (
        <>
          <Button
            size="small"
            loading={saving === "html"}
            disabled={saving === "word"}
            onClick={() => void download("html")}
          >
            {t("chat.downloadReading", "下载 HTML")}
          </Button>
          <Button
            size="small"
            loading={saving === "word"}
            disabled={saving === "html"}
            onClick={() => void download("word")}
          >
            {t("chat.downloadWord", "下载 Word")}
          </Button>
        </>
      )}
      <Dropdown
        trigger={["click"]}
        menu={{
          items: [
            {
              key: "preview",
              label: t("chat.previewWord", "预览 Word 原件"),
              onClick: preview,
            },
            desktop
              ? {
                  key: "open",
                  label: t("chat.openNativeFile", "用本机应用打开"),
                  onClick: () =>
                    void request(url + "/open", { method: "POST" }).catch(() =>
                      message.error(
                        t("chat.fileUnavailable", "文件暂时无法打开，请重试"),
                      ),
                    ),
                }
              : null,
          ],
        }}
      >
        <Button
          size="small"
          type="text"
          aria-label={t("chat.moreFileActions", "更多文件操作")}
          icon={<Ellipsis size={16} />}
        />
      </Dropdown>
    </>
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
  const singleReport = rows.length === 1 && /\.docx$/i.test(rows[0].name);
  const error = () =>
    message.error(t("chat.fileUnavailable", "文件暂时无法打开，请重试"));
  const kind = preview && getDocKind(preview.name);
  const reading = rows.find(
    (row) => readingUrl === `${base}/${row.id}/reading`,
  );
  return (
    <section className={styles.card}>
      {(heading != null || !singleReport) && (
        <strong>
          {heading ??
            t("chat.turnDeliverables", {
              defaultValue:
                "本轮生成 {{created}} 个文件，更新 {{updated}} 个文件",
              created,
              updated: rows.length - created,
            })}
        </strong>
      )}
      <ul>
        {rows.map((entry) => {
          const url = `${base}/${entry.id}`;
          return (
            <li
              key={entry.id}
              className={singleReport ? styles.report : undefined}
            >
              <span className={styles.name}>
                {fileTreeIcon(entry.name, 16)}
                <span title={entry.name}>{entry.name}</span>
              </span>
              <small>
                {entry.kind === "created"
                  ? t("chat.createdFile", "新建")
                  : t("chat.updatedFile", "更新")}
              </small>
              {/\.docx$/i.test(entry.name) ? (
                <span className={styles.wordActions}>
                  <WordActions
                    entry={entry}
                    url={url}
                    read={() => setReadingUrl(url + "/reading")}
                    preview={() => setPreview(entry)}
                  />
                </span>
              ) : (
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
              )}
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
