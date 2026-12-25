import { act, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ChatMessage } from "../hooks/sseHelpers";
import MessageList from "./MessageList";

vi.mock("../../../context/AgentContext", () => ({
  useAgent: () => ({
    agents: [],
    activeAgent: { agent_id: "host", name: "Expert" },
  }),
}));
vi.mock("./MessageBubble", () => ({ default: () => null }));
vi.mock("./MessageSender", () => ({ ExpertMessageAvatar: () => null }));
vi.mock("./AssistantTurnView", () => ({ default: () => null }));
vi.mock("./TurnTimelineRail", () => ({ default: () => null }));

afterEach(() => {
  vi.useRealTimers();
});

it("reports live progress through the whole turn without announcing clock ticks", () => {
  vi.useFakeTimers();
  const start = Date.now();
  const user: ChatMessage = {
    id: "u",
    role: "user",
    timestamp: start,
    content: "Help",
  };
  const task: ChatMessage = {
    id: "t",
    role: "assistant",
    status: "streaming",
    timestamp: start,
    content: "",
    toolData: { name: "task" },
  };
  const props = {
    isStreaming: true,
    thinkingStartedAt: start,
    liveSpeakers: ["host"],
  };
  const { rerender } = render(<MessageList {...props} messages={[user]} />);
  expect(screen.getByRole("status")).toHaveTextContent("正在准备回答");
  act(() => {
    vi.advanceTimersByTime(62_000);
  });
  rerender(<MessageList {...props} messages={[user, task]} />);
  const status = screen.getByRole("status");
  expect(status).toHaveTextContent("正在处理子任务");
  expect(screen.getByRole("timer")).toHaveTextContent("1:02");
  expect(status).not.toContainElement(screen.getByRole("timer"));
  const done: ChatMessage = { ...task, status: "done" };
  rerender(<MessageList {...props} messages={[user, done]} />);
  expect(screen.getByRole("status")).toHaveTextContent("正在整理回答");
  expect(screen.getByRole("timer")).toHaveTextContent("1:02");
  rerender(<MessageList messages={[user, done]} />);
  expect(screen.queryByRole("timer")).toBeNull();
  expect(screen.queryByRole("status")).toBeNull();
});

it("keeps named members without a host timer after the host finishes", () => {
  render(
    <MessageList
      messages={[]}
      liveSpeakers={["Jessie"]}
      thinkingStartedAt={Date.now()}
    />,
  );
  expect(screen.getByRole("status")).toHaveTextContent("Jessie 正在回答");
  expect(screen.queryByRole("timer")).toBeNull();
});
