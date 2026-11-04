import { describe, expect, it } from "vitest";
import { toWorkspaceRelativePath } from "./workspacePath";

describe("company workspace paths", () => {
  it.each([
    "C:/Users/example/Downloads/.kxcz/ABC123/report.pdf",
    "C:\\Users\\example\\Downloads\\.kxcz\\ABC123\\report.pdf",
    "/home/example/.kxcz/agents/ABC123/report.pdf",
    "/company/.kxcz/workspaces/ABC123/report.pdf",
    "/company/.octop/workspaces/ABC123/report.pdf",
    "/home/example/.octop/agents/ABC123/report.pdf",
  ])("opens %s relative to the current expert", (path) => {
    expect(toWorkspaceRelativePath(path, "ABC123")).toBe("/report.pdf");
  });

  it("keeps another expert's file outside this workspace", () => {
    const path = "C:/Users/example/Downloads/.kxcz/OTHER/report.pdf";
    expect(toWorkspaceRelativePath(path, "ABC123")).toBe(`/${path}`);
  });
});
