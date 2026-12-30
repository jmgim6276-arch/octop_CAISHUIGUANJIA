import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import {
  contractsApi,
  type Contract,
  type ContractDialog,
  type Finding,
} from "../../api/modules/contracts";
import { customersApi } from "../../api/modules/customers";
import ContractsPage from "./index";

vi.mock("../../api/modules/customers", () => ({
  customersApi: { list: vi.fn() },
}));
vi.mock("../../api/modules/contracts", () => ({
  contractsApi: {
    scan: vi.fn(),
    list: vi.fn(),
    create: vi.fn(),
    remove: vi.fn(),
    dialogs: vi.fn(),
    createDialog: vi.fn(),
    appendTurn: vi.fn(),
    linkRecord: vi.fn(),
    removeDialog: vi.fn(),
    get: vi.fn(),
    decide: vi.fn(),
    revised: vi.fn(),
  },
}));

const first: Finding = {
  id: "reply-0",
  source: "general",
  level: "B",
  title: "答复时间待确认",
  reason: "请核对通知条款",
  quote: "及时答复",
  suggestion: "按约定期限书面答复",
  paragraph: 0,
  start: 0,
  end: 4,
  issue: null,
  status: "pending",
  replacement: "",
};
const second = { ...first, id: "reply-1", paragraph: 1, start: 1, end: 5 };
const options = { customer_id: "", mode: "all", stance: "甲方" } as const;
const doc: Contract = {
  ...options,
  id: "sample",
  version: "v1",
  filename: "示例.docx",
  customer_name: "",
  created_at: "2026-01-01",
  updated_at: "2026-01-01",
  revision: 1,
  manual: 0,
  tax_rules: false,
  count: 2,
  accepted: 0,
  ignored: 0,
  paragraphs: [
    { path: "p0", text: "及时答复。" },
    {
      path: "p1",
      text: "📋及时答复。",
      grid: { table: 0, row: 0, col: 0, span: 1 },
    },
  ],
  findings: [first, second],
};
const saved: ContractDialog = {
  ...options,
  id: "dialog-1",
  title: "租赁合同咨询",
  updated_at: doc.updated_at,
  turns: [{ text: "请审查租赁合同", file: "旧租约.docx", reply: "confirm" }],
  record_id: "",
};
const linked: ContractDialog = {
  ...saved,
  id: "dialog-2",
  title: "设备采购咨询",
  turns: [{ text: "请检查设备采购条款", file: doc.filename, reply: "confirm" }],
  record_id: doc.id,
};

const accept = {
  id: second.id,
  status: "accepted",
  replacement: second.suggestion,
} as const;
function accepted(issue: string | null = null): Contract {
  return {
    ...doc,
    version: "v2",
    accepted: 1,
    findings: [first, { ...second, ...accept, issue }],
  };
}

function open(path = "/contracts?id=sample") {
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={[path]}>
      <ContractsPage />
    </MemoryRouter>,
  );
  return user;
}

describe("contract workbench", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.stubGlobal("CSS", { ...globalThis.CSS, escape: (id: string) => id });
    vi.mocked(customersApi.list).mockResolvedValue([]);
    vi.mocked(contractsApi.list).mockResolvedValue([]);
    vi.mocked(contractsApi.dialogs).mockResolvedValue([]);
    vi.mocked(contractsApi.createDialog).mockImplementation(
      async ({ text, reply, file, ...context }) => ({
        ...saved,
        ...context,
        title: "新会话",
        turns: [{ text, reply, file }],
      }),
    );
    vi.mocked(contractsApi.appendTurn).mockImplementation(
      async (id, { text, reply, file, ...context }) => ({
        ...saved,
        ...context,
        id,
        turns: [...saved.turns, { text, reply, file }],
      }),
    );
    vi.mocked(contractsApi.linkRecord).mockImplementation(
      async (id, record_id) => ({ ...linked, id, record_id }),
    );
    vi.mocked(contractsApi.create).mockResolvedValue(doc);
    vi.mocked(contractsApi.get).mockResolvedValue(doc);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("starts with an editable prompt and asks for a file only after sending the review request", async () => {
    const user = open("/contracts");
    const input = await screen.findByRole("textbox", { name: "entryHint" });
    expect(input).toHaveValue("");
    expect(
      screen.getByRole("button", { name: "draftChip" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "templatesChip" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "reviewChip" }));
    expect(input).toHaveValue("reviewPrompt");
    expect(screen.queryByText("needFile")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "start" }),
    ).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "send" }));
    expect(await screen.findByText("needFile")).toBeInTheDocument();
    expect(contractsApi.createDialog).toHaveBeenCalledWith(
      expect.objectContaining({
        ...options,
        text: "reviewPrompt",
        reply: "needFile",
      }),
    );
    expect(contractsApi.create).not.toHaveBeenCalled();
  });

  it("clears a file error on the next valid drop and uploads only the selected DOCX", async () => {
    const user = open("/contracts");
    const target = await screen.findByRole("textbox", { name: "entryHint" });
    await user.click(screen.getByRole("button", { name: "reviewChip" }));
    const file = new File(["content"], "采购合同.docx");
    const drop = (file: File) =>
      fireEvent.drop(target, { dataTransfer: { files: [file] } });
    drop(new File(["content"], "合同.pdf"));
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(contractsApi.create).not.toHaveBeenCalled();
    drop(file);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "send" }));
    expect(contractsApi.create).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "start" }));
    expect(contractsApi.create).toHaveBeenCalledWith(options, file);
  });

  it("opens the uploaded contract in place and starts a scan without creating a duplicate", async () => {
    const staged = { ...doc, scanned: false, count: 0, findings: [] };
    vi.mocked(contractsApi.get).mockResolvedValue(staged);
    vi.mocked(contractsApi.scan).mockResolvedValue({
      ...doc,
      scanned: true,
      version: "v2",
    });
    const user = open();
    await user.click(await screen.findByRole("button", { name: "rvReview" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", {
        name: "rvReview",
      }),
    );
    expect(
      await screen.findByRole("button", { name: "rescan" }),
    ).toBeInTheDocument();
    expect(contractsApi.create).not.toHaveBeenCalled();
    expect(contractsApi.scan).toHaveBeenCalledWith(
      staged,
      expect.objectContaining(options),
    );
  });
  it("navigates the original session list with arrows, Home and End", async () => {
    vi.mocked(contractsApi.dialogs).mockResolvedValue([saved, linked]);
    const user = open("/contracts");
    const first = await screen.findByTitle(saved.title);
    const last = screen.getByTitle(linked.title);
    first.focus();
    await user.keyboard("{ArrowUp}");
    expect(last).toHaveFocus();
    await user.keyboard("{Home}");
    expect(first).toHaveFocus();
    await user.keyboard("{End}");
    expect(last).toHaveFocus();
  });
  it("keeps the existing attachment until a replacement has been confirmed", async () => {
    const user = open("/contracts");
    const input = await screen.findByRole("textbox", { name: "entryHint" });
    for (const name of ["old.docx", "next.docx"]) {
      fireEvent.drop(input, {
        dataTransfer: { files: [new File(["x"], name)] },
      });
    }
    const modal = await screen.findByRole("dialog");
    await user.click(within(modal).getByRole("button", { name: "cancel" }));
    await user.click(screen.getByRole("button", { name: "send" }));
    expect(contractsApi.createDialog).toHaveBeenCalledWith(
      expect.objectContaining({ file: "old.docx" }),
    );
  });

  it("infers party and tax mode locally and waits for confirmation before uploading", async () => {
    const user = open("/contracts");
    const input = await screen.findByRole("textbox", { name: "entryHint" });
    const file = new File(["content"], "服务合同.docx");
    const picker = screen
      .getByRole("main")
      .querySelector<HTMLInputElement>('input[type="file"]')!;
    await user.upload(picker, file);
    await user.type(input, "我是乙方，想审查合同涉税问题");
    expect(
      screen.queryByRole("button", { name: "start" }),
    ).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "send" }));
    expect(
      await screen.findByRole("combobox", { name: "customer" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("combobox", { name: "stance" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "mode" })).toBeInTheDocument();
    expect(screen.getByText("乙方")).toBeInTheDocument();
    expect(screen.getByText("tax")).toBeInTheDocument();
    expect(contractsApi.createDialog).toHaveBeenCalledWith({
      text: "我是乙方，想审查合同涉税问题",
      file: file.name,
      reply: "confirm",
      customer_id: "",
      stance: "乙方",
      mode: "tax",
    });
    expect(contractsApi.create).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "start" }));
    expect(contractsApi.create).toHaveBeenCalledTimes(1);
    expect(contractsApi.create).toHaveBeenCalledWith(
      { customer_id: "", stance: "乙方", mode: "tax" },
      file,
    );
    await waitFor(() =>
      expect(contractsApi.linkRecord).toHaveBeenCalledWith(saved.id, doc.id),
    );
  });

  it("restores filenames without reusing a file and appends only to the active dialog", async () => {
    vi.mocked(contractsApi.dialogs).mockResolvedValue([saved, linked]);
    vi.mocked(contractsApi.list).mockResolvedValue([doc]);
    const user = open("/contracts");
    await user.click(await screen.findByText(saved.title));
    expect(await screen.findByText(saved.turns[0].text)).toBeInTheDocument();
    expect(screen.getByText("旧租约.docx")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "start" }),
    ).not.toBeInTheDocument();
    const text = "请重新审查合同";
    await user.type(screen.getByRole("textbox", { name: "entryHint" }), text);
    await user.click(screen.getByRole("button", { name: "send" }));
    expect(contractsApi.appendTurn).toHaveBeenCalledWith(
      saved.id,
      expect.objectContaining({ text, reply: "needFile" }),
    );
    expect(contractsApi.createDialog).not.toHaveBeenCalled();
    await user.click(screen.getByText(linked.title));
    expect(screen.queryByText(text)).not.toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "viewReview" }));
    expect(
      await screen.findByRole("article", { name: "paper" }),
    ).toBeInTheDocument();
    expect(contractsApi.get).toHaveBeenCalledWith(doc.id);
    expect(contractsApi.create).not.toHaveBeenCalled();
  });

  it("starts a fresh dialog without carrying over the previous attachment", async () => {
    vi.mocked(contractsApi.dialogs).mockResolvedValue([saved]);
    const user = open("/contracts");
    await user.click(await screen.findByText(saved.title));
    fireEvent.drop(screen.getByRole("textbox", { name: "entryHint" }), {
      dataTransfer: { files: [new File(["content"], "新租约.docx")] },
    });
    expect(await screen.findByRole("button", { name: "start" })).toBeEnabled();
    await user.click(screen.getByRole("button", { name: "newDialog" }));
    expect(screen.queryByText(saved.turns[0].text)).not.toBeInTheDocument();
    expect(screen.queryByText("新租约.docx")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "send" })).toBeDisabled();
    expect(contractsApi.create).not.toHaveBeenCalled();
  });

  it("does not create a replacement review or delete a contract if the dialog disappeared", async () => {
    vi.mocked(contractsApi.dialogs).mockResolvedValue([saved]);
    vi.mocked(contractsApi.appendTurn).mockRejectedValueOnce(
      new Error("not_found"),
    );
    const user = open("/contracts");
    await user.click(await screen.findByText(saved.title));
    await user.type(
      screen.getByRole("textbox", { name: "entryHint" }),
      "继续审核",
    );
    await user.click(screen.getByRole("button", { name: "send" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(contractsApi.appendTurn).toHaveBeenCalledTimes(1);
    expect(contractsApi.createDialog).not.toHaveBeenCalled();
    expect(contractsApi.create).not.toHaveBeenCalled();
    expect(contractsApi.remove).not.toHaveBeenCalled();
  });

  it("keeps a successful upload accessible when the dialog expires before linking", async () => {
    vi.mocked(contractsApi.dialogs).mockResolvedValue([saved]);
    vi.mocked(contractsApi.linkRecord).mockRejectedValueOnce(
      new Error("not_found"),
    );
    const user = open("/contracts");
    await user.click(await screen.findByText(saved.title));
    fireEvent.drop(screen.getByRole("textbox", { name: "entryHint" }), {
      dataTransfer: { files: [new File(["content"], doc.filename)] },
    });
    await user.click(await screen.findByRole("button", { name: "start" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(contractsApi.linkRecord).toHaveBeenCalledWith(saved.id, doc.id);
    const record = await screen.findByRole("button", { name: /^示例\.docx/ });
    expect(record).toBeEnabled();
    await user.click(record);
    expect(contractsApi.get).toHaveBeenCalledWith(doc.id);
    expect(
      await screen.findByRole("article", { name: "paper" }),
    ).toBeInTheDocument();
    expect(contractsApi.create).toHaveBeenCalledTimes(1);
    expect(contractsApi.remove).not.toHaveBeenCalled();
  });

  it("deletes only the conversation and keeps its contract in the workbench", async () => {
    vi.mocked(contractsApi.dialogs).mockResolvedValueOnce([linked]);
    vi.mocked(contractsApi.list).mockResolvedValue([doc]);
    const user = open("/contracts");
    await user.click(
      await screen.findByRole("button", {
        name: "removeDialog " + linked.title,
      }),
    );
    await user.click(await screen.findByRole("button", { name: "remove" }));
    await waitFor(() =>
      expect(contractsApi.removeDialog).toHaveBeenCalledWith(linked.id),
    );
    expect(screen.queryByText(linked.title)).not.toBeInTheDocument();
    expect(contractsApi.remove).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "workbench" }));
    expect(await screen.findByText(doc.filename)).toBeInTheDocument();
  });

  it("opens the sample and previews only the chosen repeat after a Unicode code point in a table", async () => {
    vi.mocked(contractsApi.decide).mockResolvedValueOnce(accepted());
    const user = open("/contracts");
    await user.click(await screen.findByRole("button", { name: "sample" }));
    expect(contractsApi.create).toHaveBeenCalledWith(options, undefined);
    const paper = await screen.findByRole("article", { name: "paper" });
    expect(contractsApi.get).toHaveBeenCalledWith(doc.id);
    const [original, repeat] = within(paper).getAllByRole("button", {
      name: first.quote,
    });
    expect(within(paper).getByRole("cell")).toContainElement(repeat);
    await user.click(repeat);
    expect(repeat).toHaveAttribute("aria-pressed", "true");
    const cards = within(screen.getByRole("complementary")).getAllByRole(
      "article",
    );
    expect(cards[1]).toHaveAttribute("data-active", "true");
    await user.click(within(cards[1]).getByRole("button", { name: "accept" }));
    expect(contractsApi.decide).toHaveBeenCalledWith(doc, [accept]);
    expect(original.textContent).toBe(first.quote);
    expect(repeat.querySelector("del")).toHaveTextContent(second.quote);
    expect(repeat.querySelector("ins")).toHaveTextContent(second.suggestion);
    await user.click(screen.getByRole("checkbox", { name: "preview" }));
    expect(within(paper).getByRole("cell").textContent).toBe("📋及时答复。");
  });

  it("undoes a batch against the version returned by the last save", async () => {
    const ignored: Contract = {
      ...doc,
      version: "v2",
      ignored: 2,
      findings: doc.findings.map((f) => ({ ...f, status: "ignored" })),
    };
    vi.mocked(contractsApi.decide)
      .mockResolvedValueOnce(ignored)
      .mockResolvedValueOnce(doc);
    const user = open();
    await user.click(
      await screen.findByRole("checkbox", { name: "selectAll" }),
    );
    await user.click(screen.getByRole("button", { name: "batchIgnore" }));
    await user.click(await screen.findByRole("button", { name: "undoBatch" }));
    const changes = (status: string) =>
      doc.findings.map(({ id }) => ({ id, status, replacement: "" }));
    expect(vi.mocked(contractsApi.decide).mock.calls).toEqual([
      [doc, changes("ignored")],
      [ignored, changes("pending")],
    ]);
    expect(screen.getAllByRole("button", { name: "accept" })).toHaveLength(2);
  });

  it("leaves the original and pending decisions intact if saving fails", async () => {
    vi.mocked(contractsApi.decide).mockRejectedValueOnce(new Error("offline"));
    const user = open();
    await user.click(
      (await screen.findAllByRole("button", { name: "accept" }))[1],
    );
    expect(await screen.findByRole("alert")).toHaveTextContent("failed");
    expect(screen.getByRole("cell").textContent).toBe("📋及时答复。");
    expect(screen.getAllByRole("button", { name: "accept" })).toHaveLength(2);
  });

  it("excludes an unsafe accepted change from preview and disables revised export", async () => {
    // jsdom does not support Ant Design's scrollbar pseudo-element query.
    const getStyle = window.getComputedStyle;
    vi.stubGlobal("getComputedStyle", (element: Element) => getStyle(element));
    vi.mocked(contractsApi.get).mockResolvedValueOnce(
      accepted("existing_revision"),
    );
    const user = open();
    expect(await screen.findByRole("alert")).toHaveTextContent("issue");
    expect(screen.getByRole("cell").textContent).toBe("📋及时答复。");
    await user.click(screen.getByRole("button", { name: "export" }));
    await user.click(await screen.findByText("revised"));
    const modal = within(await screen.findByRole("dialog"));
    expect(modal.getByText("noWrite")).toBeInTheDocument();
    expect(modal.getByRole("button", { name: "export" })).toBeDisabled();
    expect(contractsApi.revised).not.toHaveBeenCalled();
  });
});
