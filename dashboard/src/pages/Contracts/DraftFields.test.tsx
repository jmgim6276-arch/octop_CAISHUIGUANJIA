import { beforeEach, describe, it, expect, vi } from "vitest";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { request, requestBlob } from "../../api/request";
import { saveBlobAsFile } from "../../utils/saveBlobAsFile";
import { isInAppBrowser } from "../../utils/inAppBrowser";
import DraftFields from "./DraftFields";

vi.mock("../../api/request", () => ({
  request: vi.fn(),
  requestBlob: vi.fn(),
}));
vi.mock("../../utils/saveBlobAsFile", () => ({ saveBlobAsFile: vi.fn() }));
vi.mock("../../utils/inAppBrowser", () => ({ isInAppBrowser: vi.fn() }));
const buy = {
  name: "甲方",
  kind: "text",
  required: true,
  pending: false,
  occurrences: [],
};
const amount = { ...buy, name: "金额", kind: "amount", required: false };
const doc = {
  id: "tpl",
  title: "采购合同",
  version: "v1",
  variables: [buy, amount],
};
const blob = new Blob(["draft"]);
const api = vi.mocked(request);
const draft = vi.mocked(requestBlob);
const error = (reason: string) =>
  new Error(JSON.stringify({ error: { details: { reason } } }));
const submit = () =>
  fireEvent.click(screen.getByRole("button", { name: "draftDownload" }));
const change = (input: HTMLElement, value: string) =>
  fireEvent.change(input, { target: { value } });
describe("template draft card", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    api.mockResolvedValue(doc);
    draft.mockResolvedValue(blob);
    vi.mocked(isInAppBrowser).mockReturnValue(false);
  });
  it("validates required and control characters, omits blank optional fields and sends exact values once", async () => {
    render(<DraftFields templateId={doc.id} />);
    const field = await screen.findByLabelText("甲方");
    expect(api).toHaveBeenCalledWith(
      "/contracts/templates/tpl",
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(screen.getByText(/tplAmount/)).toHaveTextContent("draftOptional");
    submit();
    expect(screen.getByText("draftFill")).toBeInTheDocument();
    expect(field).toHaveFocus();
    for (const text of ["客户\n名称", "客户\t名称", "x".repeat(4001)]) {
      change(field, text);
      submit();
      expect(screen.getByText("tplDraftInvalid")).toBeInTheDocument();
    }
    expect(draft).not.toHaveBeenCalled();
    change(field, "示例📋");
    change(screen.getByLabelText("金额"), "  ");
    submit();
    fireEvent.submit(screen.getByRole("form"));
    expect(draft).toHaveBeenCalledTimes(1);
    expect(draft).toHaveBeenCalledWith(
      "/contracts/templates/tpl/draft",
      expect.objectContaining({
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ version: "v1", values: { 甲方: "示例📋" } }),
      }),
    );
    await waitFor(() =>
      expect(saveBlobAsFile).toHaveBeenCalledWith(
        blob,
        "采购合同-draftFileSuffix.docx",
      ),
    );
    expect(screen.getByText("draftSaved")).toBeInTheDocument();
  });
  it("keeps date and amount notation and handles arbitrary field names without object inheritance", async () => {
    api.mockResolvedValueOnce({
      ...doc,
      variables: [
        { ...buy, name: "__proto__" },
        amount,
        { ...buy, name: "日期", kind: "date" },
      ],
    });
    render(<DraftFields templateId={doc.id} />);
    change(await screen.findByLabelText("__proto__"), "客户");
    change(screen.getByLabelText("金额"), "壹万元整");
    change(screen.getByLabelText("日期"), "签字之日");
    submit();
    await waitFor(() => expect(saveBlobAsFile).toHaveBeenCalledTimes(1));
    const values = JSON.parse(String(draft.mock.calls[0][1]?.body)).values;
    expect(values["__proto__"]).toBe("客户");
    expect(values["金额"]).toBe("壹万元整");
    expect(values["日期"]).toBe("签字之日");
  });
  it.each([[], [amount]].map((variables) => ({ variables })))(
    "allows an unchanged draft with all optional or no fields ($variables)",
    async ({ variables }) => {
      api.mockResolvedValueOnce({ ...doc, variables });
      render(<DraftFields templateId={doc.id} />);
      await screen.findByText(doc.title);
      submit();
      await waitFor(() => expect(saveBlobAsFile).toHaveBeenCalledTimes(1));
      expect(draft.mock.calls[0][1]?.body).toBe(
        JSON.stringify({ version: "v1", values: {} }),
      );
    },
  );
  it("blocks pending fields and never posts until the template is confirmed", async () => {
    api.mockResolvedValueOnce({
      ...doc,
      variables: [{ ...amount, pending: true }],
    });
    render(<DraftFields templateId={doc.id} />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "tplDraftPending",
    );
    expect(screen.getByText(/tplPending/)).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "draftDownload" }),
    ).toBeDisabled();
    submit();
    expect(draft).not.toHaveBeenCalled();
  });
  it("reloads stale fields explicitly, preserving matching values and dropping removed variables", async () => {
    api
      .mockResolvedValueOnce(doc)
      .mockResolvedValueOnce({ ...doc, version: "v2", variables: [buy] });
    draft.mockRejectedValueOnce(error("stale_version"));
    render(<DraftFields templateId={doc.id} />);
    change(await screen.findByLabelText("甲方"), "示例");
    change(screen.getByLabelText("金额"), "一万元");
    submit();
    expect(await screen.findByRole("alert")).toHaveTextContent("draftStale");
    expect(
      screen.getByRole("button", { name: "draftDownload" }),
    ).toBeDisabled();
    expect(saveBlobAsFile).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("draftRefresh"));
    expect(await screen.findByLabelText("甲方")).toHaveValue("示例");
    expect(screen.queryByLabelText("金额")).toBeNull();
    expect(draft).toHaveBeenCalledTimes(1);
    submit();
    await waitFor(() => expect(saveBlobAsFile).toHaveBeenCalledTimes(1));
    expect(draft.mock.calls[1][1]?.body).toBe(
      JSON.stringify({ version: "v2", values: { 甲方: "示例" } }),
    );
  });
  it("explains missing templates and never falls through to a different template", async () => {
    api.mockRejectedValueOnce(error("not_found"));
    render(<DraftFields templateId="gone" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("draftMissing");
    expect(screen.queryByRole("form")).toBeNull();
    expect(draft).not.toHaveBeenCalled();
  });
  it("does not save an old response after switching templates or carry over values", async () => {
    let finish!: (blob: Blob) => void;
    draft.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    );
    api
      .mockResolvedValueOnce(doc)
      .mockResolvedValueOnce({ ...doc, id: "other" });
    const { rerender } = render(<DraftFields templateId={doc.id} />);
    change(await screen.findByLabelText("甲方"), "示例");
    submit();
    rerender(<DraftFields templateId="other" />);
    expect(await screen.findByLabelText("甲方")).toHaveValue("");
    expect(draft.mock.calls[0][1]?.signal?.aborted).toBe(true);
    await act(async () => finish(blob));
    expect(saveBlobAsFile).not.toHaveBeenCalled();
  });
  it("does not use an external download link in an embedded browser", async () => {
    vi.mocked(isInAppBrowser).mockReturnValue(true);
    render(<DraftFields templateId={doc.id} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("browser");
    expect(
      screen.getByRole("button", { name: "draftDownload" }),
    ).toBeDisabled();
    expect(draft).not.toHaveBeenCalled();
  });
});
