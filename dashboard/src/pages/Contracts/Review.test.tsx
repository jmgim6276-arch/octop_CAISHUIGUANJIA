import { useState } from "react";
import { afterEach, beforeEach, describe, it, expect, vi } from "vitest";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  contractsApi,
  type Contract,
  type Finding,
} from "../../api/modules/contracts";
import Review from "./Review";
import { localResults, selectedPassage } from "./ReviewTools";
import { saveBlobAsFile } from "../../utils/saveBlobAsFile";

vi.mock("../../api/modules/contracts", () => ({
  contractsApi: { decide: vi.fn(), manual: vi.fn(), report: vi.fn() },
}));
vi.mock("../../utils/saveBlobAsFile", () => ({ saveBlobAsFile: vi.fn() }));
const row: Finding = {
  id: "f",
  paragraph: 0,
  quote: "及时",
  start: 1,
  end: 3,
  level: "A",
  source: "general",
  status: "pending",
  reason: "答复不明确",
  title: "答复期限",
  suggestion: "按期",
  replacement: "",
  issue: null,
  suggestions: { strong: "当天", balanced: "按期", soft: "协商后" },
};
const doc: Contract = {
  id: "doc",
  filename: "demo.docx",
  customer_id: "",
  customer_name: "",
  created_at: "",
  updated_at: "",
  stance: "甲方",
  revision: 1,
  mode: "all",
  manual: 0,
  tax_rules: false,
  count: 2,
  accepted: 0,
  ignored: 0,
  version: "v1",
  paragraphs: [
    {
      text: "📎及时答复。及时答复。",
      path: "0",
      grid: { table: 0, row: 0, col: 0, span: 1 },
    },
    { text: "【名称】确认", path: "1" },
  ],
  findings: [
    row,
    {
      ...row,
      id: "g",
      level: "B",
      title: "条款确认",
      paragraph: 1,
      quote: "确认",
      start: 4,
      end: 6,
    },
  ],
};
function Page({
  initial = doc,
  onRescan = vi.fn(),
}: {
  initial?: Contract;
  onRescan?: (config: unknown) => Promise<void>;
}) {
  const [value, setValue] = useState(initial);
  return (
    <Review
      doc={value}
      busy={false}
      error=""
      run={(action) => action()}
      update={setValue}
      onRescan={onRescan}
      onBack={vi.fn()}
    />
  );
}
function select(node: Node, start: number, end: number) {
  const range = document.createRange();
  range.setStart(node, start);
  range.setEnd(node, end);
  Object.assign(range, {
    getBoundingClientRect: () => new DOMRect(50, 100, 150, 25),
  });
  const sel = document.getSelection()!;
  sel.removeAllRanges();
  sel.addRange(range);
  fireEvent.mouseUp(node.parentElement!);
}
describe("contract review tools", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.stubGlobal("CSS", { ...globalThis.CSS, escape: (v: string) => v });
    const style = window.getComputedStyle;
    vi.stubGlobal("getComputedStyle", (el: Element) => style(el));
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    document.getSelection()?.removeAllRanges();
  });
  it("uses original Unicode offsets even after an accepted insertion, excluding inserted or multi-paragraph selections", () => {
    const root = document.createElement("article");
    root.innerHTML =
      '<p data-paragraph="0">📎<del>及时</del><ins>三个工作日内</ins>答复。及时答复。</p><p data-paragraph="1">【名称】确认</p>';
    const range = document.createRange();
    range.setStart(root.firstChild!.lastChild!, 3);
    range.setEnd(root.firstChild!.lastChild!, 5);
    expect(selectedPassage(root, doc.paragraphs, range)).toEqual({
      paragraph: 0,
      start: 6,
      end: 8,
      quote: "及时",
    });
    range.selectNodeContents(root.querySelector("ins")!);
    expect(selectedPassage(root, doc.paragraphs, range)).toBeNull();
    range.setEnd(root.lastChild!.firstChild!, 1);
    expect(selectedPassage(root, doc.paragraphs, range)).toBeNull();
  });
  it("submits exactly the selected repetition, previews the saved manual change and undoes with the new version", async () => {
    const added: Finding = {
      ...row,
      id: "mine",
      source: "manual",
      start: 6,
      end: 8,
      status: "accepted",
      replacement: "当天",
      suggestion: "当天",
      suggestions: undefined,
    };
    const saved = {
      ...doc,
      version: "v2",
      count: 3,
      accepted: 1,
      findings: [...doc.findings, added],
    };
    vi.mocked(contractsApi.manual).mockResolvedValueOnce(saved);
    vi.mocked(contractsApi.decide).mockResolvedValueOnce(doc);
    const user = userEvent.setup();
    render(<Page />);
    const cell = screen.getByRole("cell");
    select(cell.querySelector("p")!.lastChild!, 3, 5);
    await user.click(
      within(screen.getByRole("toolbar")).getByRole("button", { name: "edit" }),
    );
    const modal = within(await screen.findByRole("dialog"));
    const input = modal.getByRole("textbox");
    expect(input).toHaveValue("及时");
    fireEvent.change(input, { target: { value: "当天" } });
    await user.click(modal.getByRole("button", { name: "rvManualSave" }));
    expect(contractsApi.manual).toHaveBeenCalledWith(doc, {
      paragraph: 0,
      start: 6,
      end: 8,
      quote: "及时",
      replacement: "当天",
    });
    expect(cell.querySelector("ins")).toHaveTextContent("当天");
    await user.click(await screen.findByRole("button", { name: "undo" }));
    expect(contractsApi.decide).toHaveBeenCalledWith(saved, [
      { id: "mine", status: "pending", replacement: "" },
    ]);
    expect(cell.querySelector("ins")).toBeNull();
  });
  it("redirects an overlapping selection to the existing card without overwriting it", async () => {
    const user = userEvent.setup();
    render(<Page />);
    select(
      screen.getByRole("cell").querySelector("[data-mark]")!.firstChild!,
      0,
      2,
    );
    await user.click(
      within(screen.getByRole("toolbar")).getByRole("button", { name: "edit" }),
    );
    const modal = within(await screen.findByRole("dialog"));
    expect(modal.getByText("manual_overlap")).toBeInTheDocument();
    expect(modal.getByRole("button", { name: "rvManualSave" })).toBeDisabled();
    expect(contractsApi.manual).not.toHaveBeenCalled();
  });
  it("moves through pending cards and accepts the actual chosen tier", async () => {
    vi.mocked(contractsApi.decide).mockResolvedValue(doc);
    render(<Page />);
    const press = (key: string) => fireEvent.keyDown(document.body, { key });
    press("ArrowDown");
    expect(document.querySelector('[data-card="g"]')).toHaveAttribute(
      "data-active",
      "true",
    );
    press("k");
    for (const [key, tier] of [
      ["1", "rvStrong"],
      ["2", "rvBalanced"],
      ["3", "rvSoft"],
    ]) {
      press(key);
      expect(
        within(document.querySelector('[data-card="f"]')!).getByRole("button", {
          name: tier,
        }),
      ).toHaveAttribute("aria-pressed", "true");
    }
    await userEvent.setup().keyboard("a");
    expect(contractsApi.decide).toHaveBeenCalledWith(doc, [
      { id: "f", status: "accepted", replacement: "协商后" },
    ]);
  });
  it("runs only local lookups and returns keyboard focus when the panel closes", async () => {
    const user = userEvent.setup();
    render(<Page />);
    const field = screen.getByRole("textbox", { name: "rvDrawerHint" });
    await user.type(field, "ai名称{Enter}");
    expect(await screen.findByText("rvEmpty")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "rvPlaceholders" }));
    expect(
      within(screen.getByRole("dialog")).getByText("【名称】"),
    ).toBeInTheDocument();
    expect(localResults(doc, { kind: "keyword", text: "答复期限" })[0].id).toBe(
      "f",
    );
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: "rvLocal" })).toHaveFocus();
    expect(contractsApi.decide).not.toHaveBeenCalled();
    expect(contractsApi.manual).not.toHaveBeenCalled();
  });
  it("offers a preview before saving a counterparty report and does not send it anywhere", async () => {
    const user = userEvent.setup();
    const accepted = {
      ...doc,
      accepted: 1,
      findings: [{ ...row, status: "accepted" as const, replacement: "按期" }],
    };
    const blob = new Blob(["<p>Local preview</p>"], { type: "text/html" });
    vi.mocked(contractsApi.report).mockResolvedValueOnce(blob);
    vi.stubGlobal(
      "URL",
      class extends URL {
        static createObjectURL = () => "blob:preview";
        static revokeObjectURL = vi.fn();
      },
    );
    render(<Page initial={accepted} />);
    await user.click(screen.getByRole("button", { name: "export" }));
    await user.click(await screen.findByText("rvExternal"));
    const modal = within(await screen.findByRole("dialog"));
    expect(contractsApi.report).toHaveBeenCalledWith(accepted, "counterparty");
    expect(modal.getByText("rvExternalHint")).toBeInTheDocument();
    expect(modal.getByTitle("rvExternal")).toHaveAttribute("sandbox", "");
    expect(modal.getByRole("link", { name: "rvOpenPreview" })).toHaveAttribute(
      "rel",
      "noopener noreferrer",
    );
    expect(saveBlobAsFile).not.toHaveBeenCalled();
    await user.click(modal.getByRole("button", { name: "rvSaveReport" }));
    await waitFor(() =>
      expect(saveBlobAsFile).toHaveBeenCalledWith(blob, "rvExternal.html"),
    );
  });
  it("leaves unscanned copies read-only until opening the start dialog", async () => {
    const user = userEvent.setup();
    render(
      <Page initial={{ ...doc, scanned: false, findings: [], count: 0 }} />,
    );
    expect(screen.getByRole("article", { name: "paper" })).toBeInTheDocument();
    expect(screen.queryByRole("complementary")).toBeNull();
    expect(screen.queryByRole("textbox", { name: "rvDrawerHint" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "rvReview" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });
});
