import { describe, expect, it } from "vitest";
import zh from "../../../locales/zh.json";
import {
  CONVERSATION_MODES,
  isRestrictedConversationMode,
  parseConversationMode,
} from "./conversationMode";

describe("conversationMode", () => {
  it("shows the Chinese modes and describes the limits of the default", () => {
    const labels = zh.chat.conversationMode;
    expect(labels[parseConversationMode(undefined)]).toBe("执行模式");
    expect(CONVERSATION_MODES.map((key) => labels[key]).sort()).toEqual(
      ["只读问答", "规划模式", "执行模式"].sort(),
    );
    expect(labels.craftHint).toContain("确认");
    expect(JSON.stringify([labels, zh.experts.defaultModeHint])).not.toMatch(
      /Ask|Plan|Craft/,
    );
  });

  it("falls back to craft", () => {
    expect(parseConversationMode(undefined)).toBe("craft");
    expect(parseConversationMode("nope")).toBe("craft");
    expect(parseConversationMode("plan")).toBe("plan");
  });

  it("treats ask and plan as restricted", () => {
    expect(isRestrictedConversationMode("ask")).toBe(true);
    expect(isRestrictedConversationMode("plan")).toBe(true);
    expect(isRestrictedConversationMode("craft")).toBe(false);
  });
});
