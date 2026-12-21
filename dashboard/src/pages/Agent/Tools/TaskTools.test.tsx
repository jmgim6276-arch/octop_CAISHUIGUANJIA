import { fireEvent, render, screen } from "@testing-library/react";
import { createInstance } from "i18next";
import { I18nextProvider } from "react-i18next";
import { beforeEach, describe, expect, it, vi } from "vitest";
import zh from "../../../locales/zh.json";
import TaskTools, { CommonTasks } from "./TaskTools";

vi.unmock("react-i18next");

const mock = vi.hoisted(() => ({
  get: vi.fn(),
  patch: vi.fn(),
  navigate: vi.fn(),
  draft: vi.fn(),
  skills: vi.fn(),
  ready: true,
  role: "member",
  bases: vi.fn(),
  capability: vi.fn(),
}));
vi.mock("react-router-dom", () => ({
  useNavigate: () => mock.navigate,
  useLocation: () => ({ state: null }),
}));
vi.mock("../../../api/modules/agentTools", () => ({
  agentToolsApi: { get: mock.get, patch: mock.patch },
}));
vi.mock("../../../api/modules/knowledgeBases", () => ({
  knowledgeBasesApi: { getCapability: mock.capability, list: mock.bases },
}));
vi.mock("../../../context/AgentContext", () => ({
  useAgent: () => ({
    agents: [
      { agent_id: "expert-A", state: mock.ready ? "running" : "stopped" },
    ],
  }),
}));
vi.mock("../../../hooks/useCurrentUser", () => ({
  useCurrentUser: () => ({
    id: 7,
    permissions: ["tools", "skills"],
    role: mock.role,
  }),
}));
vi.mock("../../Chat/hooks/chatStore", () => ({ readInputDraft: mock.draft }));
vi.mock("../Skills/useSkills", () => ({ useSkills: mock.skills }));
vi.mock("../ACP", () => ({ ACPPanel: () => null }));

const lang = createInstance();
void lang.init({
  resources: { zh: { translation: zh } },
  lng: "zh",
  fallbackLng: "zh",
  initImmediate: false,
});
const tools = [
  {
    name: "read_file",
    category: "filesystem",
    label: "读取文件",
    source: "builtin",
    enabled: true,
    disableable: false,
  },
  {
    name: "write_todos",
    category: "orchestration",
    label: "任务规划",
    source: "builtin",
    enabled: true,
    disableable: false,
  },
  {
    name: "search_knowledge",
    category: "knowledge",
    label: "知识库搜索",
    source: "builtin",
    enabled: true,
    disableable: true,
  },
];
beforeEach(() => {
  vi.clearAllMocks();
  mock.ready = true;
  mock.role = "member";
  mock.get.mockResolvedValue({ tools });
  mock.draft.mockReturnValue("");
  mock.skills.mockReturnValue({ skills: [], loading: false });
  mock.capability.mockResolvedValue({ usable: true });
  mock.bases.mockResolvedValue([
    { id: "kb1", name: "甲公司", doc_count: 1 },
    { id: "kb2", name: "乙公司", doc_count: 2 },
  ]);
});
function start() {
  render(
    <I18nextProvider i18n={lang}>
      <TaskTools agentId="expert-A" />
    </I18nextProvider>,
  );
}
async function choose(label: string) {
  fireEvent.click(await screen.findByText(label, {}, { timeout: 4000 }));
}
function expectDraft(text: string, id: string | null = null) {
  expect(mock.navigate).toHaveBeenCalledWith("/chat/expert-A", {
    state: {
      prefillInput: text,
      taskKnowledge: { agentId: "expert-A", userId: 7, id },
    },
  });
  expect(mock.patch).not.toHaveBeenCalled();
}

describe("TaskTools", () => {
  it.each(["invoice", "contract", "report"] as const)(
    "opens only an editable current-expert draft for %s",
    async (task) => {
      start();
      const copy = zh.toolSettings.tasks[task];
      await choose(copy.title);
      expectDraft(copy.prompt);
      expect(mock.capability).not.toHaveBeenCalled();
    },
  );
  it("waits for the selected library and does not send or grant permission", async () => {
    start();
    await choose("查公司制度");
    expect(mock.navigate).not.toHaveBeenCalled();
    await choose("乙公司");
    expectDraft(zh.toolSettings.tasks.policy.prompt, "kb2");
  });
  it("offers upload on a knowledge service failure", async () => {
    mock.bases.mockRejectedValueOnce(new Error("offline"));
    start();
    await choose("查公司制度");
    await choose("去对话上传制度文件");
    expectDraft(zh.toolSettings.tasks.policy.uploadPrompt);
  });
  it("never overwrites a draft without asking", async () => {
    mock.draft.mockReturnValue("上一次的内容");
    start();
    await choose("准备经营月报");
    expect(mock.draft).toHaveBeenCalledWith(
      JSON.stringify([7, "expert-A"]),
      null,
    );
    expect(mock.navigate).not.toHaveBeenCalled();
    await choose("追加到草稿");
    expectDraft("上一次的内容\n\n" + zh.toolSettings.tasks.report.prompt);
  });
  it("keeps disabled skills off and links to built-in skills", async () => {
    mock.skills.mockReturnValue({
      skills: [
        {
          slug: "ocr-and-documents",
          kind: "builtin",
          name: "文档识别",
          enabled: false,
        },
      ],
      loading: false,
    });
    start();
    await choose("整理发票台账");
    await choose("查看内置技能");
    expect(mock.navigate).toHaveBeenCalledWith("/personalization/skills", {
      state: { showBuiltinSkills: true },
    });
    expect(mock.patch).not.toHaveBeenCalled();
  });
  it("cannot substitute a same-name plugin for a disabled built-in tool", async () => {
    mock.get.mockResolvedValue({
      tools: [
        ...tools.slice(0, 2),
        { ...tools[2], enabled: false },
        { ...tools[2], source: "plugin" },
      ],
    });
    start();
    await choose("查公司制度");
    expect(mock.capability).not.toHaveBeenCalled();
    await choose("查看工具设置");
    expect(
      await screen.findByDisplayValue("search_knowledge"),
    ).toBeInTheDocument();
    expect(screen.queryByText("读取文件")).toBeNull();
    expect(screen.queryByText("ACP 协作工具")).toBeNull();
    expect(mock.patch).not.toHaveBeenCalled();
  });
  it("preserves admin, plugin and required tool access in settings", async () => {
    mock.role = "admin";
    start();
    await choose("工具设置");
    expect(await screen.findByText("ACP 协作工具")).toBeInTheDocument();
    expect(screen.getByText("插件工具")).toBeInTheDocument();
    expect(
      await screen.findByRole("switch", { name: "读取文件" }),
    ).toBeDisabled();
    await choose("仅看已停用");
    expect(await screen.findByText("未找到符合条件的工具")).toBeInTheDocument();
    await choose("常用任务");
    expect(await screen.findByText("准备经营月报")).toBeInTheDocument();
  });
  it("prevents task dispatch when the expert is stopped", async () => {
    mock.ready = false;
    start();
    const invoice = await screen.findByText("整理发票台账");
    expect(invoice.closest("button")).toBeDisabled();
    fireEvent.click(invoice);
    expect(mock.navigate).not.toHaveBeenCalled();
  });
});

describe("workbench task shortcuts", () => {
  function renderShortcuts(text = "") {
    const composer = { draft: vi.fn(() => text), apply: vi.fn() };
    const settings = vi.fn();
    render(
      <I18nextProvider i18n={lang}>
        <CommonTasks
          agentId="expert-A"
          settings={settings}
          composer={composer}
          skills={[]}
          loadingSkills={false}
        />
      </I18nextProvider>,
    );
    return { composer, settings };
  }
  it("uses the customer-specific editor and asks before appending, without navigation", async () => {
    const { composer } = renderShortcuts("现有客户草稿");
    await choose(zh.toolSettings.tasks.invoice.title);
    expect(composer.apply).not.toHaveBeenCalled();
    expect(mock.draft).not.toHaveBeenCalled();
    await choose(zh.toolSettings.tasks.append);
    expect(composer.apply).toHaveBeenCalledWith(
      "现有客户草稿\n\n" + zh.toolSettings.tasks.invoice.prompt,
      null,
    );
    expect(mock.navigate).not.toHaveBeenCalled();
  });
  it("only attaches an explicitly selected knowledge base to this draft", async () => {
    const { composer } = renderShortcuts();
    await choose(zh.toolSettings.tasks.policy.title);
    expect(composer.apply).not.toHaveBeenCalled();
    await choose("乙公司");
    expect(composer.apply).toHaveBeenCalledWith(
      zh.toolSettings.tasks.policy.prompt,
      "kb2",
    );
    expect(mock.navigate).not.toHaveBeenCalled();
  });
  it("does not bypass disabled tools or silently re-enable them", async () => {
    mock.get.mockResolvedValueOnce({
      tools: tools.map((tool) => ({ ...tool, enabled: false })),
    });
    const { composer, settings } = renderShortcuts();
    await choose(zh.toolSettings.tasks.contract.title);
    await choose(zh.toolSettings.tasks.viewSettings);
    expect(settings).toHaveBeenCalledWith("read_file");
    expect(composer.apply).not.toHaveBeenCalled();
    expect(mock.patch).not.toHaveBeenCalled();
  });
});
