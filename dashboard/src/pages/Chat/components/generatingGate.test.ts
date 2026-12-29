import { describe, expect, it } from "vitest";
import {
  awaitingVisibleAssistantReply,
  chatGeneratingPhase,
  currentGenerationPhase,
  shouldShowGenerating,
} from "./generatingGate";

describe("shouldShowGenerating", () => {
  it("is true while streaming and not loading history", () => {
    expect(shouldShowGenerating({ isStreaming: true, loading: false })).toBe(
      true,
    );
  });

  it("is false when not streaming", () => {
    expect(shouldShowGenerating({ isStreaming: false })).toBe(false);
  });

  it("is false while the initial history spinner is up", () => {
    expect(shouldShowGenerating({ isStreaming: true, loading: true })).toBe(
      false,
    );
  });

  it("stays true for late team members after the host unlocks the composer", () => {
    expect(
      shouldShowGenerating({
        isStreaming: false,
        hasLiveSpeakers: true,
      }),
    ).toBe(true);
  });
});

describe("chatGeneratingPhase", () => {
  it("shows the avatar while awaiting the first assistant", () => {
    expect(
      chatGeneratingPhase({
        isStreaming: true,
        loading: false,
        lastMessageRole: "user",
      }),
    ).toEqual({
      showFooter: true,
      showAvatar: true,
      membersOnly: false,
    });
  });

  it("hides the footer avatar once an assistant bubble exists", () => {
    expect(
      chatGeneratingPhase({
        isStreaming: true,
        lastMessageRole: "assistant",
      }),
    ).toEqual({
      showFooter: true,
      showAvatar: false,
      membersOnly: false,
    });
  });

  it("hides footer during initial history load", () => {
    expect(
      chatGeneratingPhase({
        isStreaming: true,
        loading: true,
        lastMessageRole: "user",
      }),
    ).toEqual({
      showFooter: false,
      showAvatar: false,
      membersOnly: false,
    });
  });

  it("keeps the avatar through a decision-only placeholder", () => {
    expect(
      chatGeneratingPhase({
        isStreaming: true,
        lastMessageRole: "assistant",
        awaitingVisibleReply: true,
      }),
    ).toEqual({
      showFooter: true,
      showAvatar: true,
      membersOnly: false,
    });
  });

  it("shows a members-only footer without a host avatar", () => {
    expect(
      chatGeneratingPhase({
        isStreaming: false,
        hasLiveSpeakers: true,
        lastMessageRole: "assistant",
      }),
    ).toEqual({
      showFooter: true,
      showAvatar: false,
      membersOnly: true,
    });
  });
});

describe("awaitingVisibleAssistantReply", () => {
  it("stays open for a decision stamp with no text or tool", () => {
    expect(
      awaitingVisibleAssistantReply([
        { role: "user", content: "查一下磁盘" },
        { role: "assistant", content: "", status: "streaming" },
      ]),
    ).toBe(true);
  });

  it("closes once a tool or answer is visible", () => {
    expect(
      awaitingVisibleAssistantReply([
        { role: "user", content: "查一下磁盘" },
        { role: "assistant", content: "", toolData: { name: "execute" } },
      ]),
    ).toBe(false);
    expect(
      awaitingVisibleAssistantReply([
        { role: "user", content: "查一下磁盘" },
        { role: "assistant", content: "磁盘正常" },
      ]),
    ).toBe(false);
  });
});

describe("currentGenerationPhase", () => {
  const user = { role: "user" };
  const active = { role: "assistant", status: "streaming" };
  const reading = { ...active, toolData: { name: "read_file" } };
  const written = {
    ...active,
    status: "done",
    toolData: { name: "write_file" },
  };

  it("tracks real tool events and ignores previous turns", () => {
    expect(currentGenerationPhase([user])).toBe("preparing");
    expect(currentGenerationPhase([reading])).toBe("read");
    expect(currentGenerationPhase([{ ...written, status: "streaming" }])).toBe(
      "file",
    );
    expect(currentGenerationPhase([written])).toBe("model");
    expect(currentGenerationPhase([reading, written])).toBe("read");
    expect(currentGenerationPhase([reading, user, written])).toBe("model");
  });

  it("distinguishes thinking, streaming text, and user input", () => {
    const reasoning = { ...active, contentBlocks: [{ type: "thinking" }] };
    expect(currentGenerationPhase([reasoning])).toBe("thinking");
    expect(currentGenerationPhase([{ ...reasoning, content: "Answer" }])).toBe(
      "model",
    );
    expect(
      currentGenerationPhase([{ ...reading, hitlData: { status: "pending" } }]),
    ).toBe("approval");
    expect(
      currentGenerationPhase([{ ...active, toolData: { name: "execute" } }]),
    ).toBe("tool");
  });
});
