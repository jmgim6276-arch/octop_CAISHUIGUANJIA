import type { ChatMessage } from "../hooks/sseHelpers";

function textOf(message: ChatMessage): string {
  return (message.content || "").trim();
}

function lastUserIndex(messages: ChatMessage[]): number {
  for (let i = messages.length - 1; i >= 0; i--) {
    if (messages[i].role === "user") return i;
  }
  return -1;
}

/** Local turn still on screen: from the latest user message through the end. */
function inFlightTail(current: ChatMessage[]): ChatMessage[] {
  const idx = lastUserIndex(current);
  if (idx < 0) return current;
  return current.slice(idx);
}

/**
 * True when `base` already ends with this local turn (server persisted it
 * under different ids). A later send of the same text is kept.
 */
function sameTurnAlreadyLoaded(
  base: ChatMessage[],
  tail: ChatMessage[],
): boolean {
  const tailUserIdx = lastUserIndex(tail);
  if (tailUserIdx < 0) return false;
  const tailUser = tail[tailUserIdx];
  const tailText = textOf(tailUser);
  if (!tailText) return false;
  const baseUserIdx = lastUserIndex(base);
  if (baseUserIdx < 0) return false;
  const baseUser = base[baseUserIdx];
  if (textOf(baseUser) !== tailText) return false;
  const baseTs = baseUser.timestamp || 0;
  const tailTs = tailUser.timestamp || 0;
  if (baseTs > 0 && tailTs > baseTs + 1000) return false;
  return true;
}

function isPlainReply(message: ChatMessage): boolean {
  return (
    message.role === "assistant" &&
    message.status === "done" &&
    !!textOf(message) &&
    !message.hitlData &&
    !message.toolData &&
    !message.errorInfo &&
    !message.taskInterrupted &&
    !message.attachments?.length &&
    !message.deliverables?.length &&
    !message.editedFiles?.length &&
    !message.decision &&
    !message.contentBlocks?.some((block) => block.type !== "text")
  );
}

function reviewedReply(loaded: ChatMessage[], current: ChatMessage[]) {
  const saved = loaded[loaded.length - 1];
  if (!isPlainReply(saved)) return;
  const user = loaded[lastUserIndex(loaded)];
  if (!user?.id) return;
  const start = current.findIndex(
    (m) => m.role === "user" && m.id === user.id && m.content === user.content,
  );
  if (start < 0) return;
  const next = current.findIndex((m, i) => i > start && m.role === "user");
  const index = (next < 0 ? current.length : next) - 1;
  if (index < start + 2) return;
  let before = index - 1;
  while (
    before > start &&
    current[before].toolData &&
    current[before].status === "done" &&
    current[before].speakerAgentId === saved.speakerAgentId
  ) {
    before--;
  }
  const card = current[before];
  const review = card.hitlData;
  if (
    !review?.pending_id ||
    review.submitting ||
    review.submissionError ||
    (review.status !== "approved" && review.status !== "rejected")
  ) {
    return;
  }
  const local = current[index];
  return isPlainReply(local) &&
    card.speakerAgentId === local.speakerAgentId &&
    local.speakerAgentId === saved.speakerAgentId &&
    Boolean(local.teamWrapup) === Boolean(saved.teamWrapup) &&
    local.content === saved.content
    ? { cardIndex: before, replyIndex: index }
    : undefined;
}

/**
 * Apply a server history page without dropping a turn the user just sent.
 *
 * Opening an old thread fetches history before the optimistic bubble exists.
 * The response then replaces the list and the bubble vanishes, while the
 * WebSocket turn keeps running. Messages after the last shared id are that
 * local turn and stay on screen until the server page already includes them.
 */
export function mergeHistoryWithLocalTail(
  loaded: ChatMessage[],
  current: ChatMessage[],
): ChatMessage[] {
  if (current.length === 0) return loaded;
  if (loaded.length === 0) return current;

  // A resumed stream gets a local id. Merge its card first, even on later
  // refreshes when the saved answer id would otherwise hide the card.
  const review = reviewedReply(loaded, current);
  if (review) {
    const { cardIndex, replyIndex } = review;
    const tools = current.slice(cardIndex + 1, replyIndex);
    const toolIds = new Set(tools.map((m) => m.id));
    const prefix = loaded.slice(0, -1).filter((m) => !toolIds.has(m.id));
    return [
      ...mergeHistoryWithLocalTail(prefix, current.slice(0, cardIndex + 1)),
      ...tools,
      loaded[loaded.length - 1],
      ...current.slice(replyIndex + 1),
    ];
  }

  const loadedIds = new Set(loaded.map((message) => message.id));
  const firstOverlap = current.findIndex((message) =>
    loadedIds.has(message.id),
  );

  if (firstOverlap < 0) {
    const tail = inFlightTail(current);
    if (sameTurnAlreadyLoaded(loaded, tail)) return loaded;
    return [...loaded, ...tail];
  }

  let lastOverlap = firstOverlap;
  for (let i = current.length - 1; i >= 0; i--) {
    if (loadedIds.has(current[i].id)) {
      lastOverlap = i;
      break;
    }
  }

  const olderPrefix = current.slice(0, firstOverlap);
  const localTail = current.slice(lastOverlap + 1);
  const base = [...olderPrefix, ...loaded];
  if (localTail.length === 0) return base;

  const overlapId = current[lastOverlap].id;
  const loadedOverlap = loaded.findIndex((message) => message.id === overlapId);
  const serverAfter = loadedOverlap >= 0 ? loaded.slice(loadedOverlap + 1) : [];
  if (serverAfter.length === 0) return [...base, ...localTail];
  if (sameTurnAlreadyLoaded(serverAfter, localTail)) return base;
  return [...base, ...localTail];
}
