import { describe, expect, it } from "vitest";
import { groupDeliverables } from "./TurnDeliverables";
import type { ChatMessage } from "../hooks/useChat";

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
