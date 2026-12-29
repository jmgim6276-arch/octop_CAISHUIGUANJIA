// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  Conversation,
  ConversationQuery,
} from "../../api/modules/conversations";
import { MemoryRouter } from "react-router-dom";
import Conversations from "./index";
import TaskTabs from "./TaskTabs";
import { useConversations } from "./useConversations";

const mock = vi.hoisted(() => ({
  list: vi.fn(),
  remote: vi.fn(),
  user: 1,
  agents: [] as { agent_id: string; name: string; bridge?: boolean }[],
  onStream: vi.fn(),
  history: vi.fn(),
  rebind: vi.fn(),
}));
vi.mock("../../api/request", () => ({ request: mock.history }));
vi.mock("../../utils/saveBlobAsFile", () => ({ saveBlobAsFile: vi.fn() }));
vi.mock("../Chat/components/ExpertAgentAvatar", () => ({
  default: () => null,
}));
vi.mock("../Chat/utils/deleteConversation", () => ({
  confirmDeleteConversation: vi.fn(),
  deleteConversation: vi.fn(),
}));
vi.mock("../../api/modules/conversations", () => ({
  conversationsApi: { list: mock.list },
}));
vi.mock("../../api/modules/octopThreads", () => ({
  octopThreadsApi: { list: mock.remote, rebind: mock.rebind },
}));
vi.mock("../../hooks/useCurrentUser", () => ({
  useCurrentUser: () => ({ id: mock.user }),
}));
vi.mock("../../context/AgentContext", () => ({
  useAgent: () => ({
    agents: mock.agents,
    archivedAgents: [
      { agent_id: "old", name: "旧专家", company_archived: true },
    ],
  }),
}));
vi.mock("../Chat/hooks/chatStore", () => ({ onStreamEvent: mock.onStream }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key, i18n: { language: "zh" } }),
}));

const row: Conversation = {
  agent_id: "a",
  agent_name: "My Expert",
  thread_id: "mine",
  title: "Review",
  channel_type: "dashboard",
  source: "expert",
  pinned: false,
  last_active: 23,
  status: "pending",
  customer_ids: [],
  customer_names: [],
};
const page = {
  rows: [row],
  total: 1,
  counts: { all: 1, pending: 1, running: 0, completed: 0 },
};

beforeEach(() => {
  mock.user = 1;
  mock.agents = [];
  mock.list.mockReset().mockResolvedValue(page);
  mock.remote.mockReset();
  mock.onStream.mockReset().mockReturnValue(() => {});
});
afterEach(() => cleanup());

describe("conversation history", () => {
  it("reads retired experts without binding, editing, or exposing internal messages", async () => {
    mock.list.mockResolvedValue({
      ...page,
      rows: [{ ...row, agent_id: "old" }],
    });
    mock.history.mockResolvedValue({
      messages: [
        { type: "human", data: { content: "原问题" } },
        { type: "tool", data: { content: "隐藏工具" } },
        {
          type: "ai",
          data: {
            content: [
              { type: "thinking", thinking: "隐藏分析" },
              { type: "text", text: "原答复" },
            ],
          },
        },
      ],
    });
    render(
      <MemoryRouter initialEntries={["/conversations?agent=old"]}>
        <Conversations />
      </MemoryRouter>,
    );
    fireEvent.click(await screen.findByText("Review"));
    expect(await screen.findByText("原答复")).toBeInTheDocument();
    expect(screen.getByText("原问题")).toBeInTheDocument();
    expect(screen.queryByText(/隐藏/)).toBeNull();
    expect(screen.queryByText("conversations.new")).toBeNull();
    expect(screen.queryByLabelText("conversations.menu")).toBeNull();
    expect(mock.history).toHaveBeenCalledWith(
      "/agents/old/threads/mine/history/export",
      { signal: expect.any(AbortSignal) },
    );
    expect(mock.rebind).not.toHaveBeenCalled();
  });
  it("marks the active filter and clears it via All", () => {
    const change = vi.fn();
    render(
      <TaskTabs onChange={change} status="pending" counts={page.counts} />,
    );
    const tabs = screen.getAllByRole("button");
    expect(tabs).toHaveLength(4);
    expect(tabs[1].getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(tabs[2]);
    expect(change).toHaveBeenCalledWith("running");
    fireEvent.click(tabs[0]);
    expect(change).toHaveBeenCalledWith(undefined);
  });

  it("keeps customer and agent filters, discards rows immediately on user change", async () => {
    const filters = {
      agent: "a",
      customer: "c",
      status: "pending",
      limit: 5,
    } as const;
    const { result, rerender } = renderHook(() => useConversations(filters));
    await waitFor(() => expect(result.current.rows).toEqual([row]));
    expect(mock.list).toHaveBeenCalledWith(
      expect.objectContaining(filters),
      expect.any(AbortSignal),
    );
    mock.list.mockResolvedValueOnce({ ...page, rows: [], total: 0 });
    mock.user = 2;
    rerender();
    expect(result.current.rows).toEqual([]);
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.total).toBe(0);
  });

  it("never overwrites a changed query with a slow response", async () => {
    let finish: (data: typeof page) => void = () => {};
    mock.list.mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve;
      }),
    );
    mock.list.mockResolvedValueOnce({ ...page, rows: [], total: 0 });
    const { result, rerender } = renderHook(
      (query: ConversationQuery) => useConversations(query),
      { initialProps: { q: "a" } },
    );
    rerender({ q: "b" });
    await waitFor(() => expect(result.current.loading).toBe(false));
    await act(async () => finish(page));
    expect(result.current.rows).toEqual([]);
  });

  it("limits initial workbench fetch, still lists records after 200", async () => {
    mock.list.mockImplementation(({ limit, offset }: ConversationQuery) =>
      Promise.resolve({
        ...page,
        total: 210,
        rows: Array.from(
          { length: Math.min(210 - (offset || 0), limit || 20) },
          (_, i) => ({ ...row, thread_id: String((offset || 0) + i) }),
        ),
      }),
    );
    const { result, rerender } = renderHook(
      (limit: number) => useConversations({ limit }),
      { initialProps: 5 },
    );
    await waitFor(() => expect(result.current.rows).toHaveLength(5));
    expect(mock.list).toHaveBeenCalledTimes(1);
    rerender(220);
    await waitFor(() => expect(result.current.rows).toHaveLength(210));
    expect(result.current.rows[209].thread_id).toBe("209");
  });

  it("does not turn quiet cloud conversations into completed tasks", async () => {
    mock.agents = [{ agent_id: "bridge:1:agent", name: "Cloud", bridge: true }];
    mock.remote.mockResolvedValue([
      { thread_id: "cloud1", last_active: 1, title: "old" },
      { thread_id: "cloud2", last_active: 99, awaiting_user: true },
    ]);
    const { result } = renderHook(() => useConversations({ source: "cloud" }));
    await waitFor(() => expect(result.current.rows).toHaveLength(2));
    expect(result.current.counts).toEqual({
      all: 2,
      pending: 1,
      running: 0,
      completed: 0,
    });
    expect(result.current.rows[0].thread_id).toBe("cloud2");
    expect(mock.list).not.toHaveBeenCalled();
  });
});
