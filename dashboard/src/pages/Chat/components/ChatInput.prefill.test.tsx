import {
  connectorsApi,
  type ConnectorInstance,
  type ConnectorCatalogEntry,
} from "../../../api/modules/connectors";
import { waitFor } from "@testing-library/react";
import { afterEach } from "vitest";

import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, act } from "@testing-library/react";
import { createRef } from "react";

vi.mock("../../../hooks/useIsMobile", () => ({
  useIsMobile: () => false,
}));

vi.mock("../../../hooks/useSlashCommands", () => ({
  useSlashCommands: () => ({
    commands: [],
    labelFor: (cmd: string) => cmd,
  }),
}));

vi.mock("../../../hooks/useVoiceInput", () => ({
  useVoiceInput: () => ({
    recording: false,
    transcribing: false,
    realtime: false,
    start: vi.fn(),
    stop: vi.fn(),
    toggle: vi.fn(),
  }),
}));

vi.mock("../../../hooks/useKeepInVisualViewport", () => ({
  useKeepInVisualViewport: () => undefined,
}));

vi.mock("../../../hooks/viewport", () => ({
  isPwaDisplay: () => false,
  needsComposerVisualViewportFix: () => false,
}));

const mockFiles = vi.hoisted(() => ({
  files: [] as {
    filename: string;
    url: string;
    kind: "file";
    workspacePath: string;
  }[],
  pick: vi.fn(),
}));

vi.mock("../hooks/useChatAttachments", () => ({
  useChatAttachments: () => ({
    attachments: mockFiles.files,
    uploading: false,
    dragOver: false,
    fileInputRef: { current: null },
    folderInputRef: { current: null },
    handleFileSelect: mockFiles.pick,
    handleFolderSelect: vi.fn(),
    handleFileChange: vi.fn(),
    removeAttachment: vi.fn(),
    clearAttachments: vi.fn(),
    restoreAttachments: vi.fn(),
    handlePaste: vi.fn(),
    handleDragEnter: vi.fn(),
    handleDragLeave: vi.fn(),
    handleDragOver: vi.fn(),
    handleDrop: vi.fn(),
  }),
}));

const drafts = vi.hoisted(() => new Map<string, string>());
vi.mock("../hooks/chatStore", () => ({
  consumePendingPrefillAttachments: () => [],
  onSteerRestore: () => () => {},
  readInputDraft: (agentId: string) =>
    agentId === "agent-2" ? "target expert draft" : drafts.get(agentId) ?? "",
  writeInputDraft: vi.fn((agent: string, _thread: string, text: string) =>
    drafts.set(agent, text),
  ),
}));

vi.mock("./ChatInputPreviewBar", () => ({
  default: () => null,
}));

vi.mock("./ChatInputActionsRow", () => ({
  default: ({
    onSubmit,
    canSend,
  }: {
    onSubmit: () => void;
    canSend: boolean;
  }) => (
    <button type="button" disabled={!canSend} onClick={onSubmit}>
      send
    </button>
  ),
}));

vi.mock("./ChatQueuedMessages", () => ({
  default: () => null,
}));

vi.mock("./SlashCommandMenu", () => ({
  default: () => null,
}));

vi.mock("./MentionPickerMenu", () => ({
  default: () => null,
  buildMentionItems: () => [],
}));

vi.mock("../hooks/useSlashMentionInput", () => ({
  useSlashMentionInput: ({
    text,
    setText,
    onSubmitRef,
  }: {
    text: string;
    setText: (v: string) => void;
    onSubmitRef: { current: () => void };
  }) => ({
    slashMenuOpen: false,
    slashMenuIndex: 0,
    setSlashMenuIndex: vi.fn(),
    mentionMenuOpen: false,
    mentionMenuIndex: 0,
    setMentionMenuIndex: vi.fn(),
    mentionQuery: "",
    mentionAgents: [],
    slashMenuFlat: [],
    slashMenuGroups: [],
    slashPickerGroups: [],
    slashMenuItems: [],
    mentionItems: [],
    filesLoading: false,
    filesError: null,
    runSlashCommand: vi.fn(),
    matchSlashCommand: () => null,
    handleMentionSelect: vi.fn(),
    handleSlashSelect: vi.fn(),
    handleTextChange: setText,
    handleKeyDown: (e: { key: string; preventDefault: () => void }) => {
      if (e.key === "Enter" && !e.preventDefault) return;
      void text;
      void onSubmitRef;
    },
  }),
}));

import ChatInput, { type ChatInputHandle } from "./ChatInput";

beforeEach(() => {
  vi.clearAllMocks();
  drafts.clear();
});

describe("ChatInput prefill clear-on-send", () => {
  it("does not restore stale initialText after send (skill-card prefill path)", async () => {
    // Mirrors welcome skill/quick-card flow:
    // 1) setPrefillText fills the composer imperatively while parent initialText
    //    is still ""
    // 2) parent keeps the prefill in a ref and re-passes it as initialText on
    //    the next render (e.g. after send updates chat state)
    // 3) composer must stay empty after send — not re-filled from that prop
    const onSend = vi.fn();
    const onCancel = vi.fn();
    const onNewChat = vi.fn();
    const inputRef = createRef<ChatInputHandle>();

    const { rerender } = render(
      <ChatInput
        ref={inputRef}
        onSend={onSend}
        onCancel={onCancel}
        onNewChat={onNewChat}
        isStreaming={false}
        initialText=""
        agentId="agent-1"
        threadId="thread-1"
      />,
    );

    const textarea = screen.getByRole("textbox") as HTMLTextAreaElement;
    const prefill = "请填写收件人：";

    act(() => {
      inputRef.current?.setPrefillText(prefill);
    });
    expect(textarea.value).toBe(prefill);

    fireEvent.click(screen.getByRole("button", { name: "send" }));
    expect(onSend).toHaveBeenCalledWith(prefill, undefined);
    expect(textarea.value).toBe("");

    // Parent re-render still holding the prefill string in initialText
    rerender(
      <ChatInput
        ref={inputRef}
        onSend={onSend}
        onCancel={onCancel}
        onNewChat={onNewChat}
        isStreaming={true}
        initialText={prefill}
        agentId="agent-1"
        threadId="thread-1"
      />,
    );

    expect(textarea.value).toBe("");
  });

  it("clears parent prefill via onComposerCleared so edited text cannot be overwritten", () => {
    const onSend = vi.fn();
    const onCancel = vi.fn();
    const onNewChat = vi.fn();
    const inputRef = createRef<ChatInputHandle>();
    let parentPrefill = "";

    const { rerender } = render(
      <ChatInput
        ref={inputRef}
        onSend={onSend}
        onCancel={onCancel}
        onNewChat={onNewChat}
        isStreaming={false}
        initialText=""
        onComposerCleared={() => {
          parentPrefill = "";
        }}
        agentId="agent-1"
        threadId="thread-1"
      />,
    );

    const textarea = screen.getByRole("textbox") as HTMLTextAreaElement;
    const prefill = "请填写收件人：";
    parentPrefill = prefill;

    act(() => {
      inputRef.current?.setPrefillText(prefill);
    });
    fireEvent.change(textarea, {
      target: { value: `${prefill}\n张三` },
    });

    fireEvent.click(screen.getByRole("button", { name: "send" }));
    expect(onSend).toHaveBeenCalledWith(`${prefill}\n张三`, undefined);
    expect(textarea.value).toBe("");
    expect(parentPrefill).toBe("");

    rerender(
      <ChatInput
        ref={inputRef}
        onSend={onSend}
        onCancel={onCancel}
        onNewChat={onNewChat}
        isStreaming={true}
        initialText={parentPrefill}
        onComposerCleared={() => {
          parentPrefill = "";
        }}
        agentId="agent-1"
        threadId="thread-1"
      />,
    );

    expect(textarea.value).toBe("");
  });

  it("separates drafts on fast customer changes and does not restore a sent draft", () => {
    const input = createRef<ChatInputHandle>();
    const props = {
      agentId: "agent-1",
      draftOwnerId: 7,
      threadId: "existing",
      onSend: vi.fn(),
      onNewChat: vi.fn(),
      onCancel: vi.fn(),
      isStreaming: false,
    };
    const view = (customerId: string) => (
      <ChatInput {...props} ref={input} customerId={customerId} />
    );
    const { rerender } = render(view("first"));
    act(() => input.current!.setPrefillText("First draft"));
    rerender(view("second"));
    expect(input.current?.getDraft()).toBe("");
    act(() => input.current!.setPrefillText("Second draft"));
    rerender(view("first"));
    expect(input.current?.getDraft()).toBe("First draft");
    fireEvent.click(screen.getByText("send"));
    rerender(view("second"));
    expect(input.current?.getDraft()).toBe("Second draft");
    rerender(view("first"));
    expect(input.current?.getDraft()).toBe("");
  });

  it("restores the target agent draft instead of carrying stale prefill", () => {
    const props = {
      onSend: vi.fn(),
      onCancel: vi.fn(),
      onNewChat: vi.fn(),
      isStreaming: false,
      initialText: "previous expert prompt",
      threadId: null,
    };
    const { rerender } = render(<ChatInput {...props} agentId="agent-1" />);

    const textarea = screen.getByRole("textbox") as HTMLTextAreaElement;
    expect(textarea.value).toBe("previous expert prompt");

    rerender(<ChatInput {...props} agentId="agent-2" />);

    expect(textarea.value).toBe("target expert draft");
  });

  it("sends immediately in a team room while a turn is still streaming", () => {
    const onSend = vi.fn();
    const onQueue = vi.fn();
    render(
      <ChatInput
        onSend={onSend}
        onQueue={onQueue}
        onCancel={vi.fn()}
        onNewChat={vi.fn()}
        isStreaming
        isTeam
        agentId="team-1"
        threadId="thread-1"
      />,
    );
    const textarea = screen.getByRole("textbox") as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: "second question" } });
    fireEvent.click(screen.getByRole("button", { name: "send" }));
    expect(onSend).toHaveBeenCalledWith("second question", undefined);
    expect(onQueue).not.toHaveBeenCalled();
  });
});

const qcc = {
  kind: "qcc",
  name: "企查查",
  phase: "available",
} as ConnectorCatalogEntry;
const mine = {
  instance_id: "my-instance",
  display_name: "我的企查查",
  status: "active",
  kind: "qcc",
  mcp_server_name: "qcc_1",
  owner_user_id: 7,
  has_credentials: true,
  shared: false,
  can_manage: true,
} as ConnectorInstance;
const text = "用企查查查一下客户资料";
const props = {
  draftOwnerId: 7,
  canRequestConnector: true,
  onSend: vi.fn(),
  onConnectorsChange: vi.fn(),
  onCancel: vi.fn(),
  onNewChat: vi.fn(),
  isStreaming: false,
  agentId: "agent-1",
  threadId: "thread-1",
};

vi.mock("../../Agent/Connectors", () => ({
  ConnectorConfigDrawer: ({
    onSaved,
    onClose,
    fromChat,
  }: {
    onSaved: () => void;
    onClose: () => void;
    fromChat: boolean;
  }) =>
    fromChat && (
      <button
        onClick={() => {
          onSaved();
          onClose();
        }}
      >
        save credentials
      </button>
    ),
}));

describe("ChatInput connector authorization", () => {
  beforeEach(() => {
    vi.spyOn(connectorsApi, "catalog").mockResolvedValue([qcc]);
    vi.spyOn(connectorsApi, "listInstances").mockResolvedValue([mine]);
    vi.spyOn(connectorsApi, "testInstance").mockResolvedValue({ ok: true });
    mockFiles.files = [];
    // rc-dialog measures the scrollbar via a pseudo-element unsupported by jsdom.
    const computed = window.getComputedStyle.bind(window);
    vi.spyOn(window, "getComputedStyle").mockImplementation((element) =>
      computed(element),
    );
    sessionStorage.clear();
  });
  afterEach(() => {
    vi.restoreAllMocks();
    sessionStorage.clear();
  });

  function request() {
    fireEvent.change(screen.getByRole("textbox"), { target: { value: text } });
    fireEvent.click(screen.getByRole("button", { name: "send" }));
  }

  it("connects in place, re-reads the current user's instances and sends only after confirmation", async () => {
    vi.mocked(connectorsApi.listInstances).mockResolvedValueOnce([]);
    render(<ChatInput {...props} />);
    request();
    fireEvent.click(await screen.findByText("chat.connectTask.connect"));
    fireEvent.click(await screen.findByText("save credentials"));
    const send = await screen.findByText("chat.connectTask.continue");
    expect(props.onSend).not.toHaveBeenCalled();
    fireEvent.click(send);
    await waitFor(() =>
      expect(props.onSend).toHaveBeenCalledWith(text, undefined, {
        selectedConnectors: ["qcc_1"],
      }),
    );
    expect(props.onSend).toHaveBeenCalledTimes(1);
    expect(props.onConnectorsChange).not.toHaveBeenCalled();
    expect(connectorsApi.testInstance).toHaveBeenCalledWith("my-instance");
    expect(screen.getByRole("textbox")).toHaveValue("");
  });

  it("does not re-enable disabled connections and cancellation preserves the draft", async () => {
    vi.mocked(connectorsApi.listInstances).mockResolvedValue([
      { ...mine, status: "disabled" },
    ]);
    render(<ChatInput {...props} />);
    request();
    await screen.findByText("chat.connectTask.disabled");
    expect(screen.queryByText("chat.connectTask.connect")).toBeNull();
    expect(screen.queryByText("chat.connectTask.continue")).toBeNull();
    fireEvent.click(screen.getByText("common.cancel"));
    expect(screen.getByRole("textbox")).toHaveValue(text);
    expect(props.onSend).not.toHaveBeenCalled();
    expect(connectorsApi.testInstance).not.toHaveBeenCalled();
  });

  it("can switch to an upload without leaking even default connectors", async () => {
    const { rerender } = render(
      <ChatInput {...props} selectedConnectors={["default-server"]} />,
    );
    request();
    fireEvent.click(await screen.findByText("chat.connectTask.upload"));
    expect(mockFiles.pick).toHaveBeenCalledOnce();
    expect(props.onSend).not.toHaveBeenCalled();
    mockFiles.files = [
      {
        kind: "file",
        filename: "tax.xlsx",
        url: "/preview",
        workspacePath: "uploads/tax.xlsx",
      },
    ];
    rerender(<ChatInput {...props} selectedConnectors={["default-server"]} />);
    fireEvent.click(await screen.findByText("chat.connectTask.filesOnly"));
    expect(props.onSend).toHaveBeenCalledWith(
      "chat.connectTask.filesInstruction\n" + text,
      mockFiles.files,
      { selectedConnectors: [] },
    );
    expect(connectorsApi.testInstance).not.toHaveBeenCalled();
  });

  it("does not probe other users' connections and requires a choice for multiple accounts", async () => {
    const shared = {
      ...mine,
      owner_user_id: 8,
      owner_username: "team",
      shared: true,
      mcp_server_name: "qcc_2",
      instance_id: "shared",
      can_manage: false,
    };
    vi.mocked(connectorsApi.listInstances)
      .mockResolvedValueOnce([mine, shared])
      .mockResolvedValue([shared]);
    render(<ChatInput {...props} />);
    request();
    await screen.findByText("chat.connectTask.choose");
    expect(screen.queryByText("chat.connectTask.continue")).toBeNull();
    fireEvent.click(screen.getByText("common.cancel"));
    request();
    fireEvent.click(await screen.findByText("chat.connectTask.continue"));
    await waitFor(() =>
      expect(props.onSend).toHaveBeenCalledWith(text, undefined, {
        selectedConnectors: ["qcc_2"],
      }),
    );
    expect(connectorsApi.testInstance).not.toHaveBeenCalled();
  });

  it("never silently substitutes a different connection at dispatch", async () => {
    vi.mocked(connectorsApi.listInstances)
      .mockResolvedValueOnce([mine])
      .mockResolvedValue([{ ...mine, instance_id: "new-id" }]);
    render(<ChatInput {...props} />);
    request();
    fireEvent.click(await screen.findByText("chat.connectTask.continue"));
    await screen.findByText("chat.connectTask.changed");
    expect(props.onSend).not.toHaveBeenCalled();
  });

  it("keeps the same draft for retry when the probe fails and queues the authorized turn only once", async () => {
    const onQueue = vi.fn().mockReturnValue("ok");
    vi.mocked(connectorsApi.testInstance).mockResolvedValueOnce({ ok: false });
    render(<ChatInput {...props} isStreaming onQueue={onQueue} />);
    request();
    fireEvent.click(await screen.findByText("chat.connectTask.continue"));
    await screen.findByText("chat.connectTask.notReady");
    expect(onQueue).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("chat.connectTask.continue"));
    await waitFor(() => expect(onQueue).toHaveBeenCalledTimes(1));
    expect(onQueue).toHaveBeenCalledWith(
      expect.objectContaining({
        text,
        composerContext: expect.objectContaining({ connectors: ["qcc_1"] }),
      }),
    );
    expect(props.onSend).not.toHaveBeenCalled();
  });

  it("refreshes a pending prompt but discards late verification after switching experts", async () => {
    const first = render(<ChatInput {...props} />);
    request();
    await screen.findByText("chat.connectTask.continue");
    first.unmount();
    const { rerender } = render(<ChatInput {...props} initialText={text} />);
    const send = await screen.findByText("chat.connectTask.continue");
    let finish!: () => void;
    vi.mocked(connectorsApi.testInstance).mockImplementation(
      () =>
        new Promise((resolve) => {
          finish = () => resolve({ ok: true });
        }),
    );
    fireEvent.click(send);
    await waitFor(() => expect(finish).toBeDefined());
    rerender(<ChatInput {...props} agentId="another-expert" />);
    await act(async () => finish());
    expect(props.onSend).not.toHaveBeenCalled();
    expect(screen.queryByText("chat.connectTask.continue")).toBeNull();
  });

  it("does not interrupt a selected connection, a read-only conversation, or a remote chat", () => {
    const { rerender } = render(
      <ChatInput
        {...props}
        availableConnectors={[
          { label: "企查查", kind: "qcc", mcp_server_name: "qcc_1" },
        ]}
        selectedConnectors={["qcc_1"]}
      />,
    );
    request();
    rerender(<ChatInput {...props} conversationMode="ask" />);
    request();
    rerender(<ChatInput {...props} canRequestConnector={false} />);
    request();
    expect(connectorsApi.listInstances).not.toHaveBeenCalled();
    expect(props.onSend).toHaveBeenCalledTimes(3);
  });
});
