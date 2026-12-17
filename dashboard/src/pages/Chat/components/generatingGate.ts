import { ASK_USER_TOOL_NAME } from "../../../api/types/hitl";

/**
 * Whether the chat footer should show the unified "generating" indicator.
 * One bottom status for the whole turn (no separate thinking / continuing).
 *
 * Team rooms clear ``isStreaming`` when the host unlocks the composer, but
 * members may still be generating — ``hasLiveSpeakers`` keeps the footer up.
 *
 * Stop/cancel lives only on the composer send button — this footer is status
 * text only, so it can stay visible for the entire live turn.
 */
export function shouldShowGenerating(opts: {
  isStreaming: boolean;
  loading?: boolean;
  /** Speakers still producing tokens/tools after the host turn settled. */
  hasLiveSpeakers?: boolean;
}): boolean {
  const live = Boolean(opts.isStreaming) || Boolean(opts.hasLiveSpeakers);
  return Boolean(live && !opts.loading);
}

/** Assistant row that has no text, tool, or thinking yet (decision stamp only). */
export function isInvisibleAssistantPlaceholder(message: {
  role: string;
  content?: string;
  toolData?: unknown;
  hitlData?: unknown;
  status?: string;
  attachments?: unknown[] | null;
  contentBlocks?: Array<{ content?: string }> | null;
}): boolean {
  if (message.role !== "assistant") return false;
  if (message.toolData || message.hitlData) return false;
  if (message.status === "error") return false;
  if ((message.content || "").trim()) return false;
  if ((message.attachments?.length ?? 0) > 0) return false;
  if (message.contentBlocks?.some((block) => (block.content || "").trim())) {
    return false;
  }
  return true;
}

/**
 * True until this turn has something to draw besides the footer status.
 * A decision-only placeholder must not count, or the avatar stays hidden
 * until the first tool or token.
 */
export function awaitingVisibleAssistantReply(
  messages: Array<{
    role: string;
    content?: string;
    toolData?: unknown;
    hitlData?: unknown;
    status?: string;
    attachments?: unknown[] | null;
    contentBlocks?: Array<{ content?: string }> | null;
  }>,
): boolean {
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    const message = messages[index];
    if (message.role === "user") return true;
    if (message.role === "tool") return false;
    if (
      message.role === "assistant" &&
      !isInvisibleAssistantPlaceholder(message)
    ) {
      return false;
    }
  }
  return true;
}

/**
 * Show the avatar only until the first visible assistant row. The turn clock
 * remains mounted across thinking, tool calls and the final response.
 */
export function chatGeneratingPhase(opts: {
  isStreaming: boolean;
  loading?: boolean;
  lastMessageRole?: string | null;
  hasLiveSpeakers?: boolean;
  /** Overrides the role check when a decision-only placeholder is already stored. */
  awaitingVisibleReply?: boolean;
}): {
  showFooter: boolean;
  showAvatar: boolean;
  membersOnly: boolean;
} {
  const showFooter = shouldShowGenerating(opts);
  const membersOnly = Boolean(
    showFooter && !opts.isStreaming && opts.hasLiveSpeakers,
  );
  const stillWaiting =
    opts.awaitingVisibleReply ??
    (!opts.lastMessageRole || opts.lastMessageRole === "user");
  const showAvatar = Boolean(showFooter && !membersOnly && stillWaiting);
  return { showFooter, showAvatar, membersOnly };
}

export type GenerationPhase =
  | "preparing"
  | "thinking"
  | "model"
  | "tool"
  | "file"
  | "read"
  | "task"
  | "approval";

type ProgressMessage = {
  role: string;
  status?: string;
  content?: string;
  contentBlocks?: ReadonlyArray<{ type: string }>;
  hitlData?: { status?: string };
  toolData?: { name?: string; output?: unknown };
};

/** The newest tool may have finished before a sibling in the same turn. */
export function currentGenerationPhase(
  messages: readonly ProgressMessage[],
): GenerationPhase {
  const last = messages[messages.length - 1];
  if (!last || last.role === "user") return "preparing";
  if (last.hitlData && (last.hitlData.status ?? "pending") === "pending") {
    return "approval";
  }
  for (let i = messages.length - 1; i >= 0; i--) {
    const msg = messages[i];
    if (msg.role === "user") break;
    const tool = msg.toolData;
    if (msg.status !== "streaming" || !tool?.name || tool.output !== undefined)
      continue;
    if (tool.name === ASK_USER_TOOL_NAME) return "preparing";
    if (tool.name === "task" || tool.name === "ask_agent") return "task";
    if (tool.name === "read_file") return "read";
    return /(?:write_file|edit_file|run_tax_calculation|reconcile_invoice_ledger)$/.test(
      tool.name,
    )
      ? "file"
      : "tool";
  }
  if (
    last.status === "streaming" &&
    !last.content?.trim() &&
    last.contentBlocks?.[last.contentBlocks.length - 1]?.type === "thinking"
  )
    return "thinking";
  return "model";
}
