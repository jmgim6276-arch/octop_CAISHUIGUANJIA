import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { requestBlob } from "../../../api/request";
import { saveBlobAsFile } from "../../../utils/saveBlobAsFile";
import { DeliveryFiles, groupDeliverables } from "./TurnDeliverables";
import type { ChatMessage } from "../hooks/useChat";

vi.mock("../../../api/request", () => ({ requestBlob: vi.fn() }));
vi.mock("../../../utils/saveBlobAsFile", () => ({ saveBlobAsFile: vi.fn() }));
vi.mock("../../../utils/antdMessage", () => ({ message: { error: vi.fn() } }));
beforeEach(() => {
  // jsdom does not implement the pseudo-element lookup used for modal scrollbars.
  const style = window.getComputedStyle;
  vi.spyOn(window, "getComputedStyle").mockImplementation((el) => style(el));
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

function tool(id: string, kind: "created" | "updated"): ChatMessage {
  return {
    id,
    role: "tool",
    status: "done",
    timestamp: 0,
    content: "",
    toolData: {
      callId: "provider-reuses-this",
      name: "write_file",
      artifact: {
        kxcz_deliverables: [
          { id: id.repeat(64), kind, name: "核算.md", path: "outputs/核算.md" },
        ],
      },
    },
  };
}

describe("turn deliverables", () => {
  const report = {
    id: "b".repeat(64),
    path: "outputs/核算.docx",
    name: "核算.docx",
    kind: "created" as const,
    producer: "A",
  };
  const readingHtml =
    '<!doctype html><meta name="kxcz-reading" content="1"><p>财务核算</p>';

  it("provides both downloads and direct reading from one version on its card", async () => {
    const reading = {
      type: "text/html",
      text: async () => readingHtml,
    } as Blob;
    const document = new Blob(["Word"]);
    const base = "/agents/A/threads/t%2F3/deliverables/" + report.id;
    vi.mocked(requestBlob)
      .mockResolvedValueOnce(reading)
      .mockResolvedValueOnce(document)
      .mockResolvedValueOnce(reading);
    render(<DeliveryFiles rows={[report]} agentId="A" threadId="t/3" />);
    expect(screen.getAllByRole("listitem")).toHaveLength(1);
    expect(screen.queryByText("预览")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "下载 HTML" }));
    await waitFor(() =>
      expect(saveBlobAsFile).toHaveBeenCalledWith(reading, "核算.html"),
    );
    expect(requestBlob).toHaveBeenCalledWith(
      base + "/reading",
      expect.objectContaining({ redirect: "error" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "下载 Word" }));
    await waitFor(() =>
      expect(saveBlobAsFile).toHaveBeenCalledWith(document, "核算.docx"),
    );
    expect(requestBlob).toHaveBeenCalledWith(
      base,
      expect.objectContaining({ redirect: "error" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "直接阅读" }));
    const frame = await screen.findByTitle("核算.docx · 阅读版");
    expect(frame).toHaveAttribute("sandbox", "");
    expect(frame).toHaveAttribute("srcdoc", readingHtml);
  });

  it("never saves a login page in place of either report format", async () => {
    vi.mocked(requestBlob)
      .mockResolvedValueOnce({
        type: "text/html",
        text: async () => "<html>Login</html>",
      } as Blob)
      .mockResolvedValueOnce(new Blob(["login"], { type: "text/html" }));
    render(<DeliveryFiles rows={[report]} agentId="A" threadId="t" />);
    for (const name of ["下载 HTML", "下载 Word"]) {
      const button = screen.getByRole("button", { name });
      fireEvent.click(button);
      await waitFor(() => expect(button).not.toHaveClass("ant-btn-loading"));
    }
    expect(requestBlob).toHaveBeenCalledTimes(2);
    expect(saveBlobAsFile).not.toHaveBeenCalled();
  });

  it("keeps private Word and HTML copies out of shared in-app download links", async () => {
    vi.spyOn(window.navigator, "userAgent", "get").mockReturnValue(
      "MicroMessenger",
    );
    render(<DeliveryFiles rows={[report]} agentId="A" threadId="t" />);
    expect(screen.getByRole("button", { name: "直接阅读" })).toBeVisible();
    expect(screen.getByText("请用系统浏览器登录后下载文件")).toBeVisible();
    expect(screen.queryByText("下载 HTML")).toBeNull();
    expect(screen.queryByText("下载 Word")).toBeNull();
  });

  it("groups assistant and tool receipts by version and keeps distinct experts", () => {
    const receipt = {
      ...tool("a", "created"),
      role: "assistant" as const,
      toolData: undefined,
      deliverables: [report],
    };
    const same = tool("a", "created");
    same.toolData!.artifact = {
      kxcz_deliverables: [{ ...report, producer: undefined }],
    };
    const other = { ...report, producer: "B", id: "c".repeat(64) };
    expect(
      groupDeliverables([same, receipt, { ...receipt, deliverables: [other] }]),
    ).toEqual([report, other]);
  });

  it("reads and downloads the authenticated HTML for one version without adding a second file", async () => {
    const html =
      '<!doctype html><html><head><meta name="kxcz-reading" content="1"></head><body>核算结果</body></html>';
    const reading = {
      type: "text/html; charset=utf-8",
      text: async () => html,
    } as Blob;
    vi.mocked(requestBlob).mockResolvedValueOnce(reading);
    const rows = groupDeliverables([tool("a", "created")]);
    render(<DeliveryFiles rows={rows} agentId="A" threadId="t/3" />);
    expect(screen.getByText("本轮生成 1 个文件，更新 0 个文件")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "阅读版" }));
    const frame = await screen.findByTitle("核算.md · 阅读版");
    expect(frame).toHaveAttribute("sandbox", "");
    expect(frame).toHaveAttribute("referrerpolicy", "no-referrer");
    expect(frame).toHaveAttribute("srcdoc", html);
    expect(requestBlob).toHaveBeenCalledWith(
      "/agents/A/threads/t%2F3/deliverables/" + "a".repeat(64) + "/reading",
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    fireEvent.click(screen.getByRole("button", { name: "下载 HTML" }));
    await waitFor(() =>
      expect(saveBlobAsFile).toHaveBeenCalledWith(reading, "核算-阅读版.html"),
    );
  });

  it.each([
    ["text/html", "<!doctype html><form>Login</form>"],
    [
      "text/html",
      '<meta name="kxcz-reading" content="1"><script>alert(1)</script>',
    ],
    ["text/plain", '<meta name="kxcz-reading" content="1">'],
  ])(
    "keeps the original usable after an invalid reading response: %s %s",
    async (type, html) => {
      const original = new Blob(["原文件"]);
      vi.mocked(requestBlob)
        .mockResolvedValueOnce({ type, text: async () => html } as Blob)
        .mockResolvedValueOnce(original);
      const rows = groupDeliverables([tool("a", "created")]);
      render(<DeliveryFiles agentId="a" threadId="t" rows={rows} />);
      fireEvent.click(screen.getByRole("button", { name: "阅读版" }));
      expect(await screen.findByRole("alert")).toHaveTextContent("下载原件");
      expect(document.querySelector("iframe")).toBeNull();
      expect(screen.queryByText("下载 HTML")).toBeNull();
      fireEvent.click(screen.getByRole("button", { name: "Close" }));
      fireEvent.click(screen.getByRole("button", { name: /下\s*载$/ }));
      await waitFor(() =>
        expect(saveBlobAsFile).toHaveBeenCalledWith(original, "核算.md"),
      );
    },
  );

  it("cancels the read when the source thread changes", () => {
    vi.mocked(requestBlob).mockReturnValueOnce(new Promise(() => {}));
    const rows = groupDeliverables([tool("a", "created")]);
    const { rerender } = render(
      <DeliveryFiles agentId="a" threadId="t" rows={rows} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "阅读版" }));
    const signal = vi.mocked(requestBlob).mock.calls[0][1]?.signal;
    expect(signal?.aborted).toBe(false);
    rerender(<DeliveryFiles agentId="a" threadId="other" rows={rows} />);
    expect(signal?.aborted).toBe(true);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("previews in embedded browsers without offering a public download link", async () => {
    vi.spyOn(window.navigator, "userAgent", "get").mockReturnValue(
      "MicroMessenger",
    );
    vi.mocked(requestBlob).mockResolvedValueOnce({
      type: "text/html",
      text: async () => '<meta name="kxcz-reading" content="1"><p>核算</p>',
    } as Blob);
    render(
      <DeliveryFiles
        agentId="a"
        threadId="t"
        rows={groupDeliverables([tool("f", "created")])}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "阅读版" }));
    expect(
      await screen.findByText("请用系统浏览器登录后下载 HTML 阅读版"),
    ).toBeInTheDocument();
    expect(screen.getByTitle("核算.md · 阅读版")).toHaveAttribute(
      "sandbox",
      "",
    );
    expect(screen.queryByText("下载 HTML")).toBeNull();
    expect(saveBlobAsFile).not.toHaveBeenCalled();
  });

  it("displays the final immutable version of this reply even when provider call IDs repeat", () => {
    const initial = tool("a", "created"),
      edited = tool("b", "updated"),
      later = tool("c", "updated");
    expect(groupDeliverables([initial, edited])).toEqual([
      {
        id: "b".repeat(64),
        kind: "created",
        name: "核算.md",
        path: "outputs/核算.md",
      },
    ]);
    expect(groupDeliverables([later])[0].id).toBe("c".repeat(64));
    expect(groupDeliverables([{ ...initial, toolData: undefined }])).toEqual(
      [],
    );
  });
});
