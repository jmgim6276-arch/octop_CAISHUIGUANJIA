import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import zh from "../../../locales/zh.json";
import type { ChatMessage } from "../../../pages/Chat/hooks/useChat";
import { ensureBuiltinToolRenderers } from "../ensureBuiltins";
import { builtinPluginHost } from "../host";
import { isPinnedToolUiMessage } from "../isPinnedToolUi";
import { parseOctopToolOutput } from "../parseToolOutput";
import { resolveToolRenderer } from "../registry";
import { ExpertEvidenceRenderer } from "./ExpertEvidenceRenderer";

vi.mock("./DefaultToolRenderer", () => ({ DefaultToolRenderer: () => null }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, options?: { total: number }) => {
      const labels: Record<string, string> = zh.expertEvidence;
      return (labels[key.replace("expertEvidence.", "")] ?? key).replace(
        "{{total}}",
        String(options?.total),
      );
    },
  }),
}));

const props = {
  pluginId: "builtin",
  toolName: "expert_evidence",
  status: "done" as const,
  args: { hidden: "private" },
  host: builtinPluginHost,
  isStreaming: false,
};
const policy = {
  action: "read",
  source: "企享云法规库",
  title: "示例通知",
  document_number: "财税〔2017〕58号",
  agency: "财政部",
  publication_date: "2017-07-11",
  effective: "部分失效",
  valid_from: "2017-07-11",
  valid_until: "2099-12-31",
  content: "<script>example()</script>\n第一条 [外部](https://bad.invalid)",
  summary: "第三条已废止。",
};

function expand(data: unknown) {
  render(<ExpertEvidenceRenderer {...props} data={data} />);
  const toggle = screen.getByRole("button");
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  fireEvent.click(toggle);
  expect(toggle).toHaveAttribute("aria-expanded", "true");
  return toggle;
}

describe("expert evidence", () => {
  it("distinguishes a configured source from a verified subscription", () => {
    expand({
      action: "sources",
      providers: ["qxy-open", "opencpai"],
      note: "未验证服务权限。",
    });
    expect(screen.getByText("企享云法规库 · 审小匠知识库")).toBeInTheDocument();
    expect(screen.getByText("未验证服务权限。")).toBeInTheDocument();
  });

  it("flags partial knowledge pages", () => {
    expand({ ...policy, truncated: "true" });
    expect(screen.getByText(/仅显示部分内容/)).toBeInTheDocument();
  });

  it("renders registered structured results outside the process fold only", () => {
    ensureBuiltinToolRenderers();
    const pinned = (data: unknown) =>
      isPinnedToolUiMessage({
        toolData: { name: props.toolName, output: JSON.stringify(data) },
      } as ChatMessage);
    expect(
      resolveToolRenderer({
        toolName: props.toolName,
        parsed: parseOctopToolOutput(JSON.stringify(policy)),
      })?.component,
    ).toBe(ExpertEvidenceRenderer);
    for (const action of ["read", "search", "review"])
      expect(pinned({ action })).toBe(true);
    for (const data of [
      { action: "sources" },
      { error: "unavailable" },
      undefined,
    ]) {
      expect(pinned(data)).toBe(false);
    }
  });

  it("shows the source and dates on demand and never interprets markup or arguments", () => {
    const toggle = expand(policy);
    expect(toggle).toHaveTextContent("财税〔2017〕58号");
    expect(toggle).toHaveTextContent("部分失效");
    expect(screen.getByText("企享云法规库")).toBeInTheDocument();
    expect(screen.getByText(/截止 2099-12-31/)).toBeInTheDocument();
    expect(screen.getByText(/<script>example/)).toBeInTheDocument();
    expect(screen.queryByRole("link")).toBeNull();
    expect(document.querySelector("script")).toBeNull();
    expect(document.body).not.toHaveTextContent("private");
    fireEvent.click(toggle);
    expect(screen.queryByText("第三条已废止。")).toBeNull();
  });

  it("links only to the source document in a new tab", () => {
    const url = "https://www.opencpai.com/knowledge/123";
    expand({ ...policy, url });
    const anchor = screen.getByRole("link", { name: "查看来源" });
    expect(anchor).toHaveAttribute("href", url);
    expect(anchor).toHaveAttribute("target", "_blank");
    expect(anchor).toHaveAttribute("rel", "noopener noreferrer");
  });

  it.each([
    "http://www.opencpai.com/knowledge/123",
    "https://www.opencpai.com.evil.invalid/knowledge/123",
    "https://www.opencpai.com/knowledge/../signin",
    "https://www.opencpai.com/knowledge/%2e%2e/signin",
    "https://user:pass@www.opencpai.com/knowledge/123",
    "https://www.opencpai.com/account",
    "javascript:alert(0)",
  ])("omits an unexpected URL %s", (url) => {
    expand({ ...policy, url });
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("keeps summaries distinct from the retrieved body in search results", () => {
    expand({ action: "search", source: "企享云法规库", results: [policy] });
    expect(screen.getByText("1 条")).toBeInTheDocument();
    expect(screen.getByText("第三条已废止。")).toBeInTheDocument();
    expect(screen.queryByText(/example/)).toBeNull();
  });

  it("presents unstructured search hits as plain text", () => {
    expand({ action: "search", source: "审小匠", content: "<img src=x>" });
    expect(screen.getByText("<img src=x>")).toBeInTheDocument();
    expect(document.querySelector("img")).toBeNull();
  });

  it("separates the text match from the business-date review", () => {
    const toggle = expand({
      action: "review",
      source: "企享云法规库",
      title: "测试法规",
      reference: "测试令第2号",
      article: "第三条",
      quote: "测试引文",
      as_of: "2026-01-31",
      status: "已失效",
      text_status: "匹配",
      reason: "条款已废止。",
    });
    expect(toggle).toHaveTextContent("已失效");
    expect(screen.getByText(/原文核对 · 匹配/)).toBeInTheDocument();
    expect(screen.getByText(/业务日期 2026-01-31/)).toBeInTheDocument();
    expect(screen.getByText("测试引文")).toBeInTheDocument();
    expect(screen.getByText("条款已废止。")).toBeInTheDocument();
  });

  it("does not dump raw arguments or unknown fields on errors", () => {
    expand({ error: "服务暂不可用", extra: "private" });
    expect(screen.getByText("服务暂不可用")).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("private");
  });
});
