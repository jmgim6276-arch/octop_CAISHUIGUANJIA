import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { request, requestUpload } from "../../api/request";
import ContractTemplates from "./ContractTemplates";

vi.mock("../../api/request", () => ({
  request: vi.fn(),
  requestUpload: vi.fn(),
}));

const template = {
  id: "",
  version: "source",
  title: "样本",
  contract_type: "",
  n_variables: 1,
  updated_at: "",
  paragraphs: [
    { path: "p1", text: "📋地点南京" },
    {
      path: "p2",
      text: "甲方：{{甲方}}",
      grid: { table: 0, row: 0, col: 0, span: 2 },
    },
  ],
  variables: [
    {
      name: "甲方",
      kind: "text",
      pending: true,
      required: false,
      occurrences: [{ paragraph: 1, start: 3, end: 9, quote: "{{甲方}}" }],
    },
  ],
};
const saved = {
  ...template,
  id: "one",
  version: "v1",
  updated_at: "2026-01-01",
};
const file = new File(["doc"], "示例.docx");
const props = { onDraft: vi.fn(), onFileUsed: vi.fn(), onChecking: vi.fn() };
const api = vi.mocked(request);
const upload = vi.mocked(requestUpload);

describe("private contract templates", () => {
  beforeEach(() => vi.resetAllMocks());
  it("checks an initial upload, handles a table and saves only confirmed edits", async () => {
    upload.mockResolvedValueOnce(template).mockResolvedValueOnce(saved);
    api.mockResolvedValue([saved]);
    render(<ContractTemplates {...props} initialFile={file} />);
    expect(await screen.findByText("{{甲方}}")).toBeInTheDocument();
    expect(props.onFileUsed).toHaveBeenCalledTimes(1);
    expect(props.onChecking).toHaveBeenCalledWith(true);
    expect(screen.getByRole("cell")).toHaveAttribute("colspan", "2");
    fireEvent.click(screen.getByText("tplKeep"));
    fireEvent.change(screen.getByLabelText("tplEdit"), {
      target: { value: "买方" },
    });
    fireEvent.click(screen.getByLabelText("tplRequired"));
    fireEvent.click(screen.getByText("remove"));
    expect(screen.queryByLabelText("tplEdit")).not.toBeInTheDocument();
    fireEvent.click(screen.getByText("undo"));
    expect(screen.getByLabelText("tplEdit")).toHaveValue("买方");
    const p = screen.getByText("📋地点南京");
    const range = document.createRange();
    range.setStart(p.firstChild!, 4);
    range.setEnd(p.firstChild!, 6);
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(range);
    fireEvent.mouseUp(p);
    fireEvent.click(await screen.findByText("tplMark"));
    expect(screen.getByDisplayValue("南京")).toBeInTheDocument();
    fireEvent.click(screen.getByText("tplSave"));
    await screen.findByText("tplChat");
    const form = upload.mock.calls[1][1];
    expect(form.get("file")).toBe(file);
    const body = JSON.parse(String(form.get("metadata")));
    expect(body.variables[0]).toMatchObject({
      name: "买方",
      pending: false,
      required: true,
    });
    expect(body.variables[1].occurrences).toEqual([
      { paragraph: 0, start: 3, end: 5, quote: "南京" },
    ]);
    expect(props.onChecking).toHaveBeenLastCalledWith(false);
    fireEvent.click(screen.getByText("tplChat"));
    expect(props.onDraft).toHaveBeenCalledWith("样本", "one");
  });

  it("loads and updates existing templates without uploading a new original", async () => {
    api
      .mockResolvedValueOnce([saved])
      .mockResolvedValueOnce(saved)
      .mockResolvedValueOnce({ ...saved, title: "新名称", version: "v2" });
    render(<ContractTemplates {...props} />);
    fireEvent.click(await screen.findByText("tplCheck"));
    fireEvent.change(await screen.findByLabelText("tplTitle"), {
      target: { value: "新名称" },
    });
    fireEvent.click(screen.getByText("tplSave"));
    expect(await screen.findByRole("status")).toHaveTextContent("tplSaved");
    expect(api.mock.calls[2][0]).toBe("/contracts/templates/one");
    expect(api.mock.calls[2][1]?.method).toBe("PUT");
    expect(upload).not.toHaveBeenCalled();
  });

  it("distinguishes an unavailable library from an empty one and accepts a drop", async () => {
    api
      .mockRejectedValueOnce(new Error("unavailable"))
      .mockResolvedValueOnce([]);
    upload.mockResolvedValueOnce(template);
    render(<ContractTemplates {...props} />);
    await screen.findByText("tplLoadError");
    expect(screen.queryByText("tplEmpty")).not.toBeInTheDocument();
    fireEvent.click(screen.getByText("retry"));
    await screen.findByText("tplEmpty");
    fireEvent.click(screen.getAllByText("tplNew")[0]);
    fireEvent.drop(screen.getByText("tplDrop"), {
      dataTransfer: { files: [file] },
    });
    await waitFor(() =>
      expect(
        within(screen.getByRole("complementary")).getByLabelText("tplTitle"),
      ).toHaveValue("样本"),
    );
    expect(upload).toHaveBeenCalledTimes(1);
  });
});
