import { afterEach, describe, expect, it } from "vitest";
import { parseHarnessChunk } from "../../../utils/parseHarnessChunk";
import { convertHistoryMessages } from "./useChat";
import {
  appendUserMessage,
  getSnapshot,
  ingestHarnessChunk,
  removeSession,
  setSessionTeamRoom,
} from "./chatStore";

const session = "expert-documents";
const file = {
  id: "a".repeat(64),
  kind: "created",
  producer: "A",
  name: "清单.docx",
  path: "outputs/清单.docx",
};
const messages = () => getSnapshot(session).messages;
const stream = (raw: object) =>
  ingestHarnessChunk(
    session,
    parseHarnessChunk("data: " + JSON.stringify(raw))!,
  );
const answer = { type: "token", content: "请核对以下三项。" };

describe("expert answer documents", () => {
  afterEach(() => removeSession(session));

  it("associates the final document with the answer after tool progress, without requiring usage", () => {
    stream({ type: "reasoning", content: "正在分析…" });
    stream({ type: "tool_call_chunk", id: "t", name: "read_file", args: "{}" });
    stream({
      type: "tool_result",
      messages: [{ tool_call_id: "t", content: "资料" }],
    });
    stream(answer);
    stream({ type: "state_update", data: {}, kxcz_deliverables: [file] });
    stream({ type: "done", kxcz_deliverables: [file] });
    expect(messages().filter((m) => m.deliverables)).toHaveLength(1);
    expect(messages().at(-1)).toMatchObject({
      content: answer.content,
      status: "done",
      deliverables: [file],
    });
  });

  it("does not replay another turn or an older checkpoint as a fresh result", () => {
    stream(answer);
    stream({ type: "done", kxcz_deliverables: [file] });
    appendUserMessage(session, {
      role: "user",
      content: "下一题",
      timestamp: 1,
      id: "new",
    });
    stream({ type: "state_update", data: {}, kxcz_deliverables: [file] });
    stream(answer);
    const previous = {
      id: "previous",
      additional_kwargs: { kxcz_deliverables: [file] },
    };
    stream({
      type: "state_snapshot",
      data: { messages: [previous] },
      kxcz_deliverables: [file],
    });
    stream({ type: "state_update", data: { messages: [previous] } });
    stream({
      type: "state_update",
      data: { messages: [previous, { id: "current" }] },
    });
    expect(messages().at(-1)?.deliverables).toBeUndefined();
    expect(messages()[0].deliverables).toEqual([file]);
  });

  it("accepts the last graph message only with a matching usage call if top-level delivery is absent", () => {
    stream(answer);
    stream({ type: "usage", call_id: "current", usage: { input_tokens: 10 } });
    const result = {
      id: "current",
      additional_kwargs: { kxcz_deliverables: [file] },
    };
    stream({
      type: "state_update",
      data: { messages: [{ ...result, type: "tool" }] },
    });
    stream({
      type: "state_update",
      data: { messages: [{ id: "old" }, result] },
    });
    expect(messages()[0].deliverables).toBeUndefined();
    stream({ type: "state_update", data: { messages: [result] } });
    expect(messages().at(-1)?.deliverables).toEqual([file]);
  });

  it("keeps simultaneous team answers separate", () => {
    setSessionTeamRoom(session, true);
    stream({ ...answer, agent_id: "A" });
    stream({ ...answer, agent_id: "B" });
    stream({
      type: "state_update",
      agent_id: "A",
      data: {},
      kxcz_deliverables: [file],
    });
    expect(
      messages().find((m) => m.speakerAgentId === "A")?.deliverables,
    ).toEqual([file]);
    expect(
      messages().find((m) => m.speakerAgentId === "B")?.deliverables,
    ).toBeUndefined();
  });

  it("restores verified assistant versions from history but ignores bad entries and user metadata", () => {
    const rows = convertHistoryMessages([
      { role: "user", content: "发清单", kxcz_deliverables: [file] },
      {
        role: "assistant",
        content: "清单见下方",
        kxcz_deliverables: [file, null, { ...file, id: "invalid" }],
      },
      { role: "assistant", content: "", kxcz_deliverables: [file] },
    ]);
    expect(rows).toHaveLength(3);
    expect(rows[0].deliverables).toBeUndefined();
    expect(rows[1].deliverables).toEqual([file]);
    expect(rows[2].deliverables).toEqual([file]);
  });
});
