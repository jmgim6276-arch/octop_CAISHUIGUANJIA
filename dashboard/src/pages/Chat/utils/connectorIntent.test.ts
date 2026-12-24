import { describe, it, expect } from "vitest";
import {
  clearConnectionPause,
  requestedConnectorKinds,
  restoreConnectionPause,
  saveConnectionPause,
} from "./connectorIntent";

describe("connector suggestions", () => {
  it.each([
    ["用企查查查一下这家企业", ["qcc"]],
    ["从飞书读取报表，汇总并发到企业微信", ["feishu-cli", "wecom-cli"]],
    ["Search Notion for last week's report", ["notion"]],
    ["我的邮箱里查收客户合同", ["qq-mail"]],
    ["企查查是什么？如何使用查询？", []],
    ["不要把这份月报发给钉钉", []],
    ["不能使用飞书，帮我查找附件", []],
    ["请总结这段文本\n在飞书里查询报表", []],
    ["帮我看一下普通的发票", []],
    ["不要使用企查查，查询我上传的合同", []],
    ["/help 打开企查查", []],
  ] as const)(
    "only prepares explicit service requests: %s",
    (input, expected) => {
      expect(requestedConnectorKinds(input)).toEqual(expected);
    },
  );

  it("restores only matching draft attachment paths, with no preview token or server choice", () => {
    saveConnectionPause("scope-1", "draft", [
      {
        url: "/preview?token=private",
        filename: "tax.xlsx",
        kind: "file",
        workspacePath: "uploads/tax.xlsx",
      },
      { url: "data:do-not-persist", kind: "file" },
    ]);
    expect(sessionStorage.getItem("scope-1")).not.toMatch(
      /token|private|do-not-persist/,
    );
    expect(restoreConnectionPause("scope-1", "draft", "agent-a")).toMatchObject(
      [{ filename: "tax.xlsx", workspacePath: "uploads/tax.xlsx" }],
    );
    expect(restoreConnectionPause("scope-1", "edited", "agent-a")).toBeNull();
    expect(restoreConnectionPause("scope-2", "draft", "agent-a")).toBeNull();
    clearConnectionPause("scope-1");
    expect(restoreConnectionPause("scope-1", "draft", "agent-a")).toBeNull();
  });
});
