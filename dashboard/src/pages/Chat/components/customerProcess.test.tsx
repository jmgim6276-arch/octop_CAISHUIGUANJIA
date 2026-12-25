import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { ChatMessage } from "../hooks/useChat";
import {
  deriveMessageContent,
  splitAssistantTurn,
} from "../utils/messageContent";
import { extractContentBlocks } from "../../../utils/messageParser";
import { resolveToolLabel } from "../hooks/toolDisplayNames";
import {
  getSnapshot,
  ingestHarnessChunk,
  removeSession,
} from "../hooks/chatStore";
import AssistantProcessSummary from "./AssistantProcessSummary";

vi.mock("../../../utils/localePrefs", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../../utils/localePrefs")>()),
  CUSTOMER_ZH_ONLY: true,
}));
vi.mock("./MessageBubble", () => ({
  ToolDetailsInline: () => <span>列出目录</span>,
}));
vi.mock("../../../components/Markdown/LazyMarkdown", () => ({
  default: ({ content }: { content: string }) => <span>{content}</span>,
}));

const message: ChatMessage = {
  id: "assistant",
  role: "assistant",
  timestamp: 1,
  status: "streaming",
  content: "",
};
const thought = "The user is asking me to analyze this month's income.";
const answer = "本月收入为 12 万元，明细见 Q4-Report.xlsx。";

describe("Chinese customer process display", () => {
  it("renders only status for live reasoning, even when the panel defaults to expanded", () => {
    const split = splitAssistantTurn([
      { ...message, type: "reasoning", content: thought },
    ]);
    expect(split.answerMessage).toBeNull();
    const { rerender } = render(
      <AssistantProcessSummary split={split} isStreaming />,
    );
    expect(screen.getByText("正在分析")).toBeInTheDocument();
    expect(screen.queryByText(thought)).not.toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    rerender(<AssistantProcessSummary split={split} isStreaming={false} />);
    expect(screen.getByText("已完成分析")).toBeInTheDocument();
    expect(screen.queryByText("正在分析")).not.toBeInTheDocument();
  });

  it("handles a status-only reasoning event followed by a normal answer", () => {
    const session = "customer-zh-process";
    try {
      ingestHarnessChunk(session, { type: "reasoning", content: "正在分析…" });
      const live = splitAssistantTurn(getSnapshot(session).messages);
      expect(live.answerMessage).toBeNull();
      expect(live.thinkings).toHaveLength(1);
      ingestHarnessChunk(session, {
        type: "token",
        node: "agent",
        content: answer,
      });
      ingestHarnessChunk(session, { type: "done" });
      const done = splitAssistantTurn(getSnapshot(session).messages);
      expect(done.answerMessage?.content).toBe(answer);
      expect(done.thinkings[0].isStreaming).toBe(false);
    } finally {
      removeSession(session);
    }
  });

  it("keeps the tool trace and answer after reload without exposing internal text on expansion", () => {
    const split = splitAssistantTurn(
      [
        {
          ...message,
          status: "done",
          content: thought,
          contentBlocks: extractContentBlocks([
            { type: "thinking", thinking: thought },
          ]),
        },
        {
          ...message,
          id: "tool",
          status: "done",
          toolData: { name: "ls", arguments: "{}", output: "ok" },
        },
        {
          ...message,
          id: "final",
          status: "done",
          contentBlocks: extractContentBlocks([
            { type: "thinking", thinking: "内部分析内容" },
            { type: "text", text: answer },
          ]),
        },
      ],
      { joinAnswerFragments: true },
    );
    expect(split.answerMessage?.content).toBe(answer);
    render(<AssistantProcessSummary split={split} />);
    fireEvent.click(screen.getByRole("button"));
    expect(screen.getByText("列出目录")).toBeInTheDocument();
    expect(screen.queryByText(thought)).not.toBeInTheDocument();
    expect(screen.queryByText("内部分析内容")).not.toBeInTheDocument();
  });

  it.each([
    thought,
    "Let me check the 资料清单.md file.",
    "<reasoning>内部记录</reasoning>",
  ])(
    "never paints a partial English lead or hidden tag during streaming (%s)",
    (lead) => {
      for (let i = 1; i <= lead.length; i++) {
        expect(
          deriveMessageContent({ ...message, content: lead.slice(0, i) })
            .textContent,
        ).toBe("");
      }
      expect(
        deriveMessageContent({
          ...message,
          status: "done",
          content: lead + "\n\n" + answer,
        }).textContent,
      ).toBe(answer);
    },
  );

  it("leaves customer input, quotes, file names, explicit code and brand names intact", () => {
    expect(
      deriveMessageContent({ ...message, role: "user", content: thought })
        .textContent,
    ).toBe(thought);
    for (const content of [
      answer,
      "Excel 数据透视表",
      "> " + thought,
      "`" + thought + "`",
      "ERP-2026.csv",
      "原文：" + thought,
    ]) {
      expect(deriveMessageContent({ ...message, content }).textContent).toBe(
        content,
      );
    }
  });

  it("prefers a localized tool label over an old English display name", () => {
    expect(resolveToolLabel("ls", "List directory", () => "列出目录")).toBe(
      "列出目录",
    );
    expect(resolveToolLabel("ls", "查看文件夹", () => "列出目录")).toBe(
      "查看文件夹",
    );
  });
});
