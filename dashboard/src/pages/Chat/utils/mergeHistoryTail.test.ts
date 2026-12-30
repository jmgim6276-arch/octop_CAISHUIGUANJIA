import { describe, expect, it } from "vitest";
import type { ChatMessage } from "../hooks/sseHelpers";
import { mergeHistoryWithLocalTail } from "./mergeHistoryTail";

function msg(
  id: string,
  role: ChatMessage["role"],
  content: string,
  timestamp = 1,
): ChatMessage {
  return { id, role, content, timestamp };
}

describe("mergeHistoryWithLocalTail", () => {
  const user = msg("u1", "user", "请核对报告", 1_000);
  const card: ChatMessage = {
    ...msg("review", "assistant", "", 1_200),
    status: "done",
    hitlData: {
      pending_id: "review-001",
      action_requests: [{ name: "write_file" }],
      status: "approved",
    },
  };
  const streamed: ChatMessage = {
    ...msg("stream", "assistant", "本次核对已完成。", 2_000),
    status: "done",
  };
  const persisted = { ...streamed, id: "saved", timestamp: 2_100 };
  const loaded = [user, persisted];

  it.each(["approved", "rejected"] as const)(
    "keeps the %s review card before one copy of the persisted resume reply",
    (status) => {
      const review = { ...card, hitlData: { ...card.hitlData!, status } };
      const merged = mergeHistoryWithLocalTail(loaded, [
        user,
        review,
        streamed,
      ]);
      expect(merged).toEqual([user, review, persisted]);
      expect(mergeHistoryWithLocalTail(loaded, merged)).toEqual(merged);
    },
  );

  it("keeps the card and the next in-flight turn when a refresh arrives late", () => {
    const nextUser = { ...user, id: "u2", timestamp: 3_000 };
    const nextReply: ChatMessage = {
      ...streamed,
      id: "stream2",
      status: "streaming",
    };
    const current = [user, card, streamed, nextUser, nextReply];
    expect(mergeHistoryWithLocalTail(loaded, current)).toEqual([
      user,
      card,
      persisted,
      nextUser,
      nextReply,
    ]);
  });

  it("keeps completed tool output between the review and the reply", () => {
    const tool: ChatMessage = {
      ...msg("result", "assistant", "", 1_900),
      status: "done",
      toolData: { name: "write_file", output: "ok" },
    };
    const current = [user, card, tool, streamed];
    const expected = [user, card, tool, persisted];
    expect(mergeHistoryWithLocalTail(loaded, current)).toEqual(expected);
    expect(mergeHistoryWithLocalTail([user, tool, persisted], current)).toEqual(
      expected,
    );
  });

  it("does not coalesce uncertain approvals or replies from another turn", () => {
    const uncertain = {
      ...card,
      hitlData: {
        ...card.hitlData!,
        status: "pending" as const,
        submissionError: "chat.hitl.resultUnknown",
      },
    };
    const nextUser = { ...user, id: "u2", timestamp: 3_000 };
    for (const tail of [
      [uncertain, streamed],
      [nextUser, card, streamed],
      [streamed],
    ]) {
      expect(mergeHistoryWithLocalTail(loaded, [user, ...tail])).toEqual([
        ...loaded,
        ...tail,
      ]);
    }
  });

  it.each<[string, Partial<ChatMessage>]>([
    ["streaming", { status: "streaming" }],
    ["tool", { toolData: { name: "write_file" } }],
    ["attachments", { attachments: [{ kind: "file", url: "report.pdf" }] }],
    ["edited files", { editedFiles: ["report.md"] }],
    ["different text", { content: "核对失败。" }],
    ["different speaker", { speakerAgentId: "finance" }],
    ["team wrap-up", { teamWrapup: true }],
  ])("keeps distinct local content (%s)", (_, fields) => {
    const local = { ...streamed, ...fields };
    expect(mergeHistoryWithLocalTail(loaded, [user, card, local])).toEqual([
      ...loaded,
      card,
      local,
    ]);
  });

  it("keeps a user message sent while the server page was in flight", () => {
    const loaded = [msg("old-a", "assistant", "之前的回复", 1_000)];
    const current = [msg("local-user", "user", "继续做", 5_000)];
    expect(
      mergeHistoryWithLocalTail(loaded, current).map((m) => m.content),
    ).toEqual(["之前的回复", "继续做"]);
  });

  it("keeps the in-flight assistant bubbles that follow that user message", () => {
    const loaded = [msg("old-a", "assistant", "之前的回复", 1_000)];
    const current = [
      msg("local-user", "user", "继续做", 5_000),
      msg("local-a", "assistant", "正在处理", 5_100),
    ];
    expect(mergeHistoryWithLocalTail(loaded, current).map((m) => m.id)).toEqual(
      ["old-a", "local-user", "local-a"],
    );
  });

  it("does not duplicate a turn the server already stored under new ids", () => {
    const loaded = [
      msg("old-a", "assistant", "之前的回复", 1_000),
      msg("srv-user", "user", "继续做", 5_000),
      msg("srv-a", "assistant", "做好了", 5_200),
    ];
    const current = [
      msg("local-user", "user", "继续做", 5_000),
      msg("local-a", "assistant", "做好了", 5_100),
    ];
    expect(mergeHistoryWithLocalTail(loaded, current).map((m) => m.id)).toEqual(
      ["old-a", "srv-user", "srv-a"],
    );
  });

  it("keeps a second send of the same text", () => {
    const loaded = [
      msg("u1", "user", "继续做", 1_000),
      msg("a1", "assistant", "第一次", 1_100),
    ];
    const current = [
      msg("u1", "user", "继续做", 1_000),
      msg("a1", "assistant", "第一次", 1_100),
      msg("local-user", "user", "继续做", 9_000),
    ];
    expect(mergeHistoryWithLocalTail(loaded, current).map((m) => m.id)).toEqual(
      ["u1", "a1", "local-user"],
    );
  });

  it("keeps older pages already prepended above the latest server page", () => {
    const loaded = [msg("m2", "user", "第二页", 2_000)];
    const current = [
      msg("m1", "user", "更早", 1_000),
      msg("m2", "user", "第二页", 2_000),
      msg("local-user", "user", "新的", 8_000),
    ];
    expect(mergeHistoryWithLocalTail(loaded, current).map((m) => m.id)).toEqual(
      ["m1", "m2", "local-user"],
    );
  });
});
