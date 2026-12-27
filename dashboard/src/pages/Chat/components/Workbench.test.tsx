import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { OctopAgent } from "../../../context/AgentContext";
import type { ChatMessage } from "../hooks/useChat";
import RecentTasks from "./RecentTasks";
import { WorkbenchShortcuts } from "./WorkbenchShortcuts";
import WelcomeScreen, { ExpertShortcuts } from "./WelcomeScreen";
import TaskDetails, { TaskDock, turnStatus } from "./TaskDetails";

const mocks = vi.hoisted(() => ({ list: vi.fn(), refresh: vi.fn() }));
vi.mock("../../Conversations/useConversations", () => ({
  useConversations: mocks.list,
}));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key, i18n: { language: "zh" } }),
}));
vi.mock("./ExpertAgentAvatar", () => ({ default: () => null }));
vi.mock("../../Experts/components/iconForName", () => ({
  ExpertIcon: () => null,
}));
vi.mock("./UserMessageComposerTags", () => ({
  default: () => null,
  hasUserComposerTags: () => false,
}));
vi.mock("./TurnDeliverables", () => ({
  default: () => null,
  groupDeliverables: () => [],
}));

const customer = "客户 A";
const row = {
  agent_name: "审批专家",
  agent_id: "agent-1",
  thread_id: "thread-1",
  customer_names: [customer],
  source: "expert",
  last_active: 1700000000,
  title: "检查合同",
  status: "pending",
};
const page = {
  rows: [row],
  counts: { all: 1, pending: 1, running: 0, completed: 0 },
  refresh: mocks.refresh,
};

beforeEach(() => {
  vi.clearAllMocks();
  mocks.list.mockReturnValue(page);
});

describe("workbench", () => {
  it("shows the general starting point with four local draft shortcuts", () => {
    const current = {
      agent_id: "active",
      name: "当前专家",
      state: "running",
    } as OctopAgent;
    const target = {
      ...current,
      agent_id: "contract",
      name: "合同涉税审查专家",
    };
    const choose = vi.fn();
    render(
      <>
        <WelcomeScreen agent={null} />
        <WorkbenchShortcuts
          agents={[current, target]}
          current={current}
          onChoose={choose}
        />
      </>,
    );
    expect(screen.getByRole("heading").textContent).toBe(
      "今天想处理什么工作？",
    );
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual([
      "经营分析报告",
      "税务风险自查",
      "合同涉税审查",
      "凭证核对",
    ]);
    fireEvent.click(screen.getByText("合同涉税审查"));
    expect(choose).toHaveBeenCalledWith("contract", "合同涉税审查");
    fireEvent.click(screen.getByText("凭证核对"));
    expect(choose).toHaveBeenCalledWith("active", "凭证核对");
  });
  it("never selects an ambiguous, stopped or remote expert by name", () => {
    const current = {
      agent_id: "active",
      state: "running",
      name: "当前专家",
    } as OctopAgent;
    const choose = vi.fn();
    render(
      <WorkbenchShortcuts
        current={current}
        onChoose={choose}
        agents={[
          { ...current, agent_id: "duplicate1", name: "财务总监" },
          { ...current, agent_id: "duplicate2", name: "财务总监" },
          {
            ...current,
            agent_id: "stopped",
            name: "税务风险自查专家",
            state: "stopped",
          },
          {
            ...current,
            agent_id: "remote",
            name: "合同涉税审查专家",
            bridge: true,
          },
          {
            ...current,
            agent_id: "shared",
            name: "会计准则专家",
            is_owner: false,
          },
        ]}
      />,
    );
    screen.getAllByRole("button").forEach((b) => fireEvent.click(b));
    expect(choose.mock.calls.map(([id]) => id)).toEqual([
      "active",
      "active",
      "active",
      "active",
    ]);
  });
  it("uses the selected customer for the heading and falls back to the actual expert", () => {
    const agent = { name: "审批专家" } as OctopAgent;
    const view = render(
      <WelcomeScreen
        agent={agent}
        customerName={customer}
        welcomeSuffix="请上传材料"
      />,
    );
    expect(screen.getByRole("heading").textContent).toBe(customer + "的新对话");
    expect(screen.getByText("请上传材料")).toBeTruthy();
    view.rerender(<WelcomeScreen agent={agent} />);
    expect(screen.getByRole("heading").textContent).toBe(agent.name);
  });
  it("preserves an expert mention in an editable prompt; does not send the prompt itself", () => {
    const choose = vi.fn();
    render(
      <ExpertShortcuts
        compact={false}
        cards={[
          {
            title: "风险检查",
            description: "",
            prompt: "请检查风险",
            expertName: "审批专家",
            color: "#fff",
          },
        ]}
        canManageTeam={false}
        onChoose={choose}
      />,
    );
    fireEvent.click(screen.getByText("风险检查"));
    expect(choose).toHaveBeenCalledWith(
      expect.stringMatching(/审批专家.*请检查风险/s),
    );
  });
  it("loads at most five conversations with real identifiers and preserves filters in the full list", () => {
    const open = vi.fn();
    render(
      <MemoryRouter>
        <RecentTasks customer="a/b" onOpen={open} />
      </MemoryRouter>,
    );
    fireEvent.click(
      screen.getByText("conversations.pending", { selector: "button" }),
    );
    expect(mocks.list).toHaveBeenLastCalledWith({
      limit: 5,
      status: "pending",
      customer: "a/b",
    });
    expect(screen.getByRole("link").getAttribute("href")).toBe(
      "/conversations?customer=a%2Fb&status=pending",
    );
    fireEvent.click(screen.getByText(row.title));
    expect(open).toHaveBeenCalledWith(row.thread_id, row.agent_id);
  });
  it("preserves local results and reports a partial cloud failure", () => {
    mocks.list.mockReturnValue({ ...page, cloudFailed: true });
    render(
      <MemoryRouter>
        <RecentTasks customer={null} onOpen={vi.fn()} />
      </MemoryRouter>,
    );
    expect(screen.getByText("conversations.cloudFailed")).toBeTruthy();
    expect(screen.getByText(row.title)).toBeTruthy();
  });
  it("offers a real retry if the activity endpoint is unavailable", () => {
    mocks.list.mockReturnValue({ ...page, rows: [], error: true });
    render(
      <MemoryRouter>
        <RecentTasks customer={null} onOpen={vi.fn()} />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByText("common.retry"));
    expect(mocks.refresh).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("conversations.empty")).toBeNull();
  });
  it("displays only the latest request's attachments in task details", async () => {
    const messages = ["上次文件.doc", "本次文件.doc"].map(
      (filename, i): ChatMessage => ({
        id: String(i),
        role: "user",
        content: "审查",
        timestamp: 1,
        attachments: [{ filename, url: "local", kind: "file" }],
      }),
    );
    render(
      <TaskDetails
        messages={messages}
        customerName={customer}
        isTeam={false}
        pending
        running
        mobile
        lookups={{}}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "任务详情" }));
    expect(await screen.findByText("本次文件.doc")).toBeTruthy();
    expect(screen.queryByText("上次文件.doc")).toBeNull();
    expect(screen.getByText("conversations.pending")).toBeTruthy();
  });
  it("keeps the same task references and allows docking and closing", () => {
    const change = vi.fn();
    render(
      <TaskDock
        position="right"
        onPosition={change}
        messages={[]}
        isTeam={false}
        pending={false}
        running
        customerName="A"
        mobile={false}
        lookups={{}}
        runtimeControls={<button type="button">browser</button>}
      />,
    );
    expect(
      screen.getByRole("complementary", { name: "任务详情" }),
    ).toBeTruthy();
    expect(screen.getByText("A")).toBeTruthy();
    expect(screen.getByText("conversations.running")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "移至底部" }));
    expect(change).toHaveBeenCalledWith("bottom");
    fireEvent.click(screen.getByRole("button", { name: "common.close" }));
    expect(change).toHaveBeenCalledWith("closed");
  });
  it("does not call an interrupted or unanswered task completed", () => {
    const final: ChatMessage = {
      id: "x",
      timestamp: 1,
      role: "assistant",
      content: "已完成",
    };
    expect(turnStatus(final, false, false)).toBe("completed");
    expect(turnStatus(final, false, true)).toBe("running");
    expect(turnStatus({ ...final, taskInterrupted: true }, false, false)).toBe(
      "interrupted",
    );
    expect(turnStatus(undefined, false, false)).toBe("idle");
  });
});
