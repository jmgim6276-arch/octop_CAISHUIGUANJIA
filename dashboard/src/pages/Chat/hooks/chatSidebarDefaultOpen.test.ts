import { describe, expect, it } from "vitest";
import { resolveChatSidebarDefaultOpen } from "./useChatSidebarState";
describe("history rail on the workbench", () => {
  it("does not duplicate recent tasks until explicitly opened", () => {
    expect(resolveChatSidebarDefaultOpen(null)).toBe(false);
    expect(resolveChatSidebarDefaultOpen("")).toBe(false);
    expect(resolveChatSidebarDefaultOpen("true")).toBe(true);
    expect(resolveChatSidebarDefaultOpen("false")).toBe(false);
  });
});
