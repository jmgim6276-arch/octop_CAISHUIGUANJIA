import { useMemo } from "react";
import type { ResolvedModel, TokenUsage } from "../../../api/types";
import { modelOptionValue, modelRef } from "../../../utils/modelOptions";
import type { ChatMessage } from "./useChat";

const DEFAULT_MAX = 128_000;

function readPositiveNumber(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value) && value > 0) {
    return value;
  }
  if (typeof value === "string" && value.trim()) {
    const n = Number(value);
    if (Number.isFinite(n) && n > 0) return n;
  }
  return null;
}

/** Ring label: never round a real occupancy down to 0% against a large window. */
export function contextUsedPercent(used: number, max: number): number {
  if (max <= 0 || used <= 0) return 0;
  const pct = Math.round(Math.min(used / max, 1) * 100);
  return pct === 0 ? 1 : pct;
}

function usageContextInput(
  usage: TokenUsage | null | undefined,
): number | null {
  if (!usage) return null;
  // Prefer last model-call size (context fullness), not turn-summed billing.
  const last = usage.last_input_tokens;
  if (typeof last === "number" && last > 0) return last;
  const input = readPositiveNumber(usage.input_tokens);
  if (input != null) return input;
  return readPositiveNumber(usage.prompt_tokens);
}

function modelContextWindow(m: ResolvedModel | undefined): number | null {
  if (!m) return null;
  const window =
    m.context_window ?? m.contextWindow ?? m.max_input_tokens ?? null;
  return window && window > 0 ? window : null;
}

export function useChatContextWindow(
  messages: ChatMessage[],
  contextUsage: TokenUsage | null | undefined,
  selectedModel: string | null,
  availableModels: ResolvedModel[],
  agentDefaultModel?: string | null,
  /** Global preferred model (settings active-model) used when composer is Auto. */
  activeModelRef?: string | null,
  agentConfig?: {
    max_tokens?: number | null;
    max_input_length?: number | null;
  } | null,
) {
  const chosen =
    [selectedModel, agentDefaultModel, activeModelRef]
      .map(
        (ref) =>
          ref && availableModels.find((m) => modelOptionValue(m) === ref),
      )
      .find((m): m is ResolvedModel => Boolean(m)) ?? availableModels[0];
  const modelCapacity = modelContextWindow(chosen);
  const configured = readPositiveNumber(agentConfig?.max_input_length);
  const lastTask =
    [...messages].reverse().find((m) => m.role === "user")?.content ?? "";
  let contextMaxTokens = configured ?? modelCapacity ?? DEFAULT_MAX;
  if (
    chosen &&
    modelCapacity &&
    [
      "qwen3.8-flash",
      "qwen3.7-plus",
      "qwen3.8-max",
      "qwen3-max",
      "kimi-k2.5",
    ].includes(chosen.model)
  ) {
    const tier = /逐字全文比对|全文逐条比对|全文逐字比对/.test(lastTask)
      ? modelCapacity
      : /多合同|跨合同|合同交叉|跨期对账|长报告|经营分析报告|经营复盘/.test(
          lastTask,
        )
      ? 512_000
      : 256_000;
    contextMaxTokens = Math.min(
      configured ?? tier,
      tier,
      chosen.max_input_tokens ?? modelCapacity,
      modelCapacity -
        Math.max(
          16_384,
          Math.min(
            chosen.max_tokens ?? modelCapacity,
            agentConfig?.max_tokens ?? 0,
          ),
        ),
    );
  }

  const contextUsedTokens = useMemo(() => {
    const fromStream = usageContextInput(contextUsage);
    if (fromStream != null) return fromStream;
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      const fromMsg = usageContextInput(messages[i].usage);
      if (fromMsg != null) return fromMsg;
    }
    return null;
  }, [contextUsage, messages]);

  return { contextMaxTokens, contextUsedTokens, modelCapacity };
}

/** Build ``provider/model`` ref from an active-model API payload. */
export function activeModelToRef(
  active: { provider_name?: string; model?: string } | null | undefined,
): string | null {
  const provider = (active?.provider_name || "").trim();
  const model = (active?.model || "").trim();
  if (!provider || !model) return null;
  return modelRef(provider, model);
}
