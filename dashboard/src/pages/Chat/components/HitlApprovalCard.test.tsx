import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import HitlApprovalCard from "./HitlApprovalCard";

describe("HitlApprovalCard", () => {
  it("keeps protected approvals single-use and only offers retry for a known account outage", () => {
    const onDecision = vi.fn();
    const props = {
      actions: [{ name: "execute", requires_confirmation: true }],
      status: "pending" as const,
      pendingId: "review-1",
      onDecision,
    };
    const { rerender } = render(<HitlApprovalCard {...props} submitting />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByText("chat.hitl.submitting")).toBeInTheDocument();
    rerender(
      <HitlApprovalCard {...props} submissionError="chat.hitl.resultUnknown" />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      "chat.hitl.resultUnknown",
    );
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    rerender(
      <HitlApprovalCard
        {...props}
        submissionError="chat.hitl.authUnavailable"
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      "chat.hitl.authUnavailable",
    );
    expect(
      screen.queryByRole("button", { name: "Allow" }),
    ).not.toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", { name: "Confirm once and continue" }),
    );
    expect(onDecision).toHaveBeenCalledWith(
      [{ type: "approve" }],
      undefined,
      "review-1",
    );
  });

  it("does not dump raw JSON arguments", () => {
    render(
      <HitlApprovalCard
        actions={[
          {
            name: "browser_use",
            args: { action: "dom_tree", level: "interactive" },
          },
        ]}
        status="pending"
        onDecision={vi.fn()}
      />,
    );

    expect(
      screen.getByText("Read the interactive structure of the current page"),
    ).toBeInTheDocument();
    expect(screen.queryByText(/"action"/)).not.toBeInTheDocument();
    expect(screen.queryByText(/\{\s*"action"/)).not.toBeInTheDocument();
    expect(document.querySelector("svg")).toBeTruthy();
  });

  it("approves and rejects through the decision callback", async () => {
    const onDecision = vi.fn();
    render(
      <HitlApprovalCard
        actions={[{ name: "execute", args: { command: "ls" } }]}
        status="pending"
        onDecision={onDecision}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(onDecision).toHaveBeenCalledWith([{ type: "approve" }]);

    fireEvent.click(screen.getByRole("button", { name: "Allow" }));
    fireEvent.click(await screen.findByText("Allow this tool for this chat"));
    expect(onDecision).toHaveBeenCalledWith([{ type: "approve" }], {
      mode: "allow_tools",
      tools: ["execute"],
    });

    fireEvent.click(screen.getByRole("button", { name: "Allow" }));
    fireEvent.click(await screen.findByText("Allow all for this chat"));
    expect(onDecision).toHaveBeenCalledWith([{ type: "approve" }], {
      mode: "allow_all",
    });

    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(onDecision).toHaveBeenCalledWith([
      { type: "reject", message: "Rejected by user" },
    ]);
  });

  it("uses plural allow copy when several tools are waiting", async () => {
    render(
      <HitlApprovalCard
        actions={[
          { name: "execute", args: { command: "ls" } },
          { name: "write_file", args: { path: "a.txt" } },
        ]}
        status="pending"
        onDecision={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Allow" }));
    expect(
      await screen.findByText("Allow these tools for this chat"),
    ).toBeInTheDocument();
  });

  it("shows the session policy after approval", () => {
    const { rerender } = render(
      <HitlApprovalCard
        actions={[{ name: "execute", args: { command: "ls" } }]}
        status="approved"
        resolution="allow_all"
      />,
    );
    expect(screen.getByText("Allowed all for this chat")).toBeInTheDocument();

    rerender(
      <HitlApprovalCard
        actions={[{ name: "execute", args: { command: "ls" } }]}
        status="approved"
        resolution="allow_tool"
      />,
    );
    expect(
      screen.getByText("Allowed this tool for this chat"),
    ).toBeInTheDocument();
  });

  it("does not treat a pending card without a callback as rejected", () => {
    render(
      <HitlApprovalCard
        actions={[{ name: "execute", args: { command: "ls" } }]}
        status="pending"
      />,
    );

    expect(screen.queryByText("Rejected")).not.toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});

describe("confirmation for protected operations", () => {
  it("requires explicit per-item consent and has no session bypass", () => {
    const onDecision = vi.fn();
    render(
      <HitlApprovalCard
        actions={[
          {
            name: "edit_file",
            args: { file_path: "invoice.xlsx" },
            description: "Changes invoice.xlsx in place",
            requires_confirmation: true,
          },
          {
            name: "send",
            description: "Sends the report externally",
            requires_confirmation: true,
          },
        ]}
        status="pending"
        pendingId="confirmed-card"
        onDecision={onDecision}
      />,
    );
    expect(
      screen.getByText("Changes invoice.xlsx in place"),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Allow" }),
    ).not.toBeInTheDocument();
    const run = screen.getByRole("button", {
      name: "Only run selected actions",
    });
    expect(run).toBeDisabled();
    fireEvent.click(screen.getAllByRole("checkbox")[0]);
    fireEvent.click(run);
    expect(onDecision).toHaveBeenCalledWith(
      [{ type: "approve" }, { type: "reject", message: "Rejected by user" }],
      undefined,
      "confirmed-card",
    );
  });
  it("guards against approval before the live server card arrives", () => {
    render(
      <HitlApprovalCard
        actions={[{ name: "submit", requires_confirmation: true }]}
        status="pending"
        onDecision={vi.fn()}
      />,
    );
    expect(
      screen.getByRole("button", { name: "Confirm once and continue" }),
    ).toBeDisabled();
  });
});
