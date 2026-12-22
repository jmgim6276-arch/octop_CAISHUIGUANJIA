import { useEffect, useState } from "react";
import { Alert, Button, Empty, List, Modal, Spin } from "antd";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { request, requestBlob } from "../../api/request";
import type { Conversation } from "../../api/modules/conversations";
import {
  normalizeThreadArtifacts,
  type OctopThread,
} from "../../api/modules/octopThreads";
import { message } from "../../utils/antdMessage";
import { saveBlobAsFile } from "../../utils/saveBlobAsFile";

type Item = { label: string; text: string };
type Wire = { type: string; data?: { content?: unknown } };

// Raw history exports also contain system, reasoning and tool data. Never render
// them, or turn untrusted links and images in old replies into active content.
function dialogue(messages: Wire[], user: string, expert: string): Item[] {
  return messages.flatMap(({ type, data }) => {
    if (type !== "human" && type !== "ai") return [];
    const body = data?.content;
    const text = (Array.isArray(body) ? body : [body])
      .map((part) =>
        typeof part === "string"
          ? part
          : part?.type === "text" && typeof part.text === "string"
          ? part.text
          : "",
      )
      .join("");
    return text.trim()
      ? [{ label: type === "human" ? user : expert, text }]
      : [];
  });
}

function attachments(threads: OctopThread[], agentId: string): Item[] {
  const entries = new Map<string, Item>();
  for (const thread of threads) {
    const refs = normalizeThreadArtifacts(
      thread.artifacts,
      agentId,
      thread.artifact_refs,
    );
    for (const ref of refs) {
      const path = ref.path.replace(/\\/g, "/");
      // Only this expert's relative attachments. Never follow host paths or
      // another producer's workspace from a historical tool result.
      if (
        ref.agent_id !== agentId ||
        /[:~]/.test(path) ||
        path
          .split("/")
          .some((part) => !part || part.trim() !== part || part.startsWith("."))
      )
        continue;
      if (!entries.has(path))
        entries.set(path, { label: thread.title || "", text: path });
    }
  }
  return [...entries.values()];
}

/** This view never binds a session, resumes a turn or opens an editable workspace. */
export default function ArchiveViewer({
  agentId,
  thread,
  onClose,
}: {
  agentId: string;
  thread?: Conversation;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [items, setItems] = useState<Item[]>();
  const [failed, setFailed] = useState(false);
  const base = "/agents/" + encodeURIComponent(agentId);
  const user = t("memory.conversationRole.user");
  const id = thread?.thread_id;
  const expert = thread?.agent_name;
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const result = id
      ? request<{ messages: Wire[] }>(
          base + "/threads/" + encodeURIComponent(id) + "/history/export",
          { signal },
        ).then(({ messages }) => dialogue(messages, user, expert || ""))
      : request<OctopThread[]>(base + "/threads?limit=500", { signal }).then(
          (threads) => attachments(threads, agentId),
        );
    result
      .then((data) => {
        if (!signal.aborted) setItems(data);
      })
      .catch(() => {
        if (!signal.aborted) setFailed(true);
      });
    return () => controller.abort();
  }, [agentId, base, id, user, expert]);

  async function download(path: string) {
    try {
      const blob = await requestBlob(
        base +
          "/workspace/download?from_workspace=true&path=" +
          encodeURIComponent(path),
      );
      await saveBlobAsFile(blob, path.split("/").pop() || "download");
    } catch {
      message.error(t("workspace.downloadFailed"));
    }
  }

  return (
    <Modal
      open
      width={680}
      onCancel={onClose}
      title={
        thread
          ? thread.title || t("memory.untitledThread")
          : t("experts.archiveRecentFiles", "最近 500 条对话的附件")
      }
      styles={{ body: { maxHeight: "65vh", overflow: "auto" } }}
      footer={
        <Button onClick={() => navigate("/company-membership")}>
          {t("experts.archiveExport", "前往账号页导出个人资料与聊天记录")}
        </Button>
      }
    >
      {failed ? (
        <Alert
          type="warning"
          showIcon
          message={t("memory.conversationLoadFailed")}
        />
      ) : !items ? (
        <Spin />
      ) : !items.length ? (
        <Empty
          description={
            thread
              ? t("memory.noConversationMessages")
              : t("experts.noHistoryAttachments", "没有可下载的对话附件")
          }
        />
      ) : (
        <List
          dataSource={items}
          renderItem={({ label, text }) => (
            <List.Item
              actions={
                thread
                  ? []
                  : [
                      <Button
                        key="download"
                        onClick={() => void download(text)}
                      >
                        {t("common.download")}
                      </Button>,
                    ]
              }
            >
              <div style={{ minWidth: 0, overflowWrap: "anywhere" }}>
                <strong>{label}</strong>
                <div style={{ whiteSpace: "pre-wrap" }}>{text}</div>
              </div>
            </List.Item>
          )}
        />
      )}
    </Modal>
  );
}
