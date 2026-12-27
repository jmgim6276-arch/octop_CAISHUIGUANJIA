import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import type { ResolvedModel } from "../../../api/types";
import ChatInputActionsRow from "./ChatInputActionsRow";

// `isSttAvailable()` runs at module load, so the browser APIs it probes must
// exist before this module graph is imported.
vi.hoisted(() => {
  vi.stubGlobal("MediaRecorder", class {});
  Object.defineProperty(navigator, "mediaDevices", {
    value: { getUserMedia: () => Promise.resolve() },
    configurable: true,
  });
  return true;
});

vi.mock("./ContextWindowRing", () => ({
  default: () => null,
}));

const models: ResolvedModel[] = [
  {
    provider_id: 1,
    provider_name: "Provider",
    provider_kind: "openai",
    model: "compact-model",
    name: "Compact Model",
    context_window: 128_000,
  },
];

const baseProps = {
  isMobile: false,
  isStreaming: false,
  canSend: false,
  text: "",
  polishing: false,
  uploading: false,
  recording: false,
  transcribing: false,
  availableModels: models,
  onModelChange: vi.fn(),
  onConversationModeChange: vi.fn(),
  onHitlPolicyChange: vi.fn(),
  slashPickerGroups: null,
  slashMenuItems: [],
  onSlashShortcutSelect: vi.fn(),
  onFileSelect: vi.fn(),
  onFolderSelect: vi.fn(),
  onNewChat: vi.fn(),
  onPolish: vi.fn(),
  onToggleVoice: vi.fn(),
  onCancel: vi.fn(),
  onSubmit: vi.fn(),
};

describe("ChatInputActionsRow plus menu", () => {
  it("groups attachments, commands and resources in one menu, and exposes the model next to the microphone", () => {
    render(
      <MemoryRouter>
        <ChatInputActionsRow
          {...baseProps}
          availableSkills={[]}
          onInsertSkillCommand={vi.fn()}
          availableConnectors={[]}
          onConnectorsChange={vi.fn()}
          availableKnowledgeBases={[]}
          onKnowledgeBaseIdsChange={vi.fn()}
        />
      </MemoryRouter>,
    );
    expect(screen.queryByText("添加附件")).toBeNull();
    expect(screen.queryByText("快捷指令")).toBeNull();
    const model = screen.getByTestId("composer-model");
    expect(
      model.nextElementSibling?.querySelector("svg.lucide-mic"),
    ).not.toBeNull();
    fireEvent.click(screen.getByTestId("composer-plus"));
    expect(screen.getByTestId("hitl-policy-picker")).toBeInTheDocument();
    expect(
      [...document.querySelectorAll("[data-picker]")].map((button) =>
        button.getAttribute("data-picker"),
      ),
    ).toEqual([
      "upload",
      "shortcut",
      "mode",
      "connector",
      "knowledge",
      "skill",
    ]);
    expect(screen.queryByText("Model")).toBeNull();
    expect(
      screen.queryByTestId("conversation-mode-hint"),
    ).not.toBeInTheDocument();
  });

  it.each(["Folder", "Files"])(
    "opens %s from the in-place attachment menu",
    (choice) => {
      const onFileSelect = vi.fn();
      const onFolderSelect = vi.fn();
      render(
        <MemoryRouter>
          <ChatInputActionsRow
            {...baseProps}
            onFileSelect={onFileSelect}
            onFolderSelect={onFolderSelect}
          />
        </MemoryRouter>,
      );
      fireEvent.click(screen.getByTestId("composer-plus"));
      fireEvent.click(screen.getByText("添加附件"));
      expect(screen.queryByText("快捷指令")).toBeNull();
      fireEvent.click(screen.getByRole("menuitem", { name: choice }));
      expect(onFileSelect).toHaveBeenCalledTimes(choice === "Files" ? 1 : 0);
      expect(onFolderSelect).toHaveBeenCalledTimes(choice === "Folder" ? 1 : 0);
    },
  );

  it("restores keyboard focus on Escape from a submenu and then the menu", async () => {
    render(
      <MemoryRouter>
        <ChatInputActionsRow {...baseProps} isMobile />
      </MemoryRouter>,
    );
    const more = screen.getByTestId("composer-plus");
    fireEvent.click(more);
    fireEvent.click(screen.getByText("添加附件"));
    const first = screen.getByRole("menuitem", { name: "Files" });
    await waitFor(() => expect(first).toHaveFocus());
    fireEvent.keyDown(first, { key: "ArrowDown" });
    expect(screen.getByRole("menuitem", { name: "Folder" })).toHaveFocus();
    fireEvent.keyDown(first, { key: "Escape" });
    await waitFor(() =>
      expect(screen.getByText("添加附件").closest("button")).toHaveFocus(),
    );
    fireEvent.keyDown(screen.getByText("添加附件"), { key: "Escape" });
    expect(more).toHaveFocus();
  });

  it("hides shortcuts during a task and skips write-only pickers in ask mode", () => {
    render(
      <MemoryRouter>
        <ChatInputActionsRow
          {...baseProps}
          isStreaming
          conversationMode="ask"
          availableSkills={[]}
          onInsertSkillCommand={vi.fn()}
          availableConnectors={[]}
          onConnectorsChange={vi.fn()}
        />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByTestId("composer-plus"));
    expect(screen.queryByText("快捷指令")).toBeNull();
    expect(screen.queryByText("chat.skillPicker")).toBeNull();
    expect(screen.queryByText("connectors.chatPicker")).toBeNull();
  });

  it("shows a non-interactive Ask/Plan reminder in the toolbar gap", () => {
    render(
      <MemoryRouter>
        <ChatInputActionsRow {...baseProps} conversationMode="plan" />
      </MemoryRouter>,
    );

    const hint = screen.getByTestId("conversation-mode-hint");
    expect(hint).toHaveTextContent("chat.conversationMode.planReminder");
    expect(hint.parentElement?.className).not.toMatch(/actionsRowCompact/);
    expect(
      screen.queryByTestId("conversation-mode-picker"),
    ).not.toBeInTheDocument();
  });

  it("keeps the Ask/Plan reminder on mobile without a toolbar button", () => {
    render(
      <MemoryRouter>
        <ChatInputActionsRow {...baseProps} isMobile conversationMode="ask" />
      </MemoryRouter>,
    );

    const hint = screen.getByTestId("conversation-mode-hint");
    expect(hint).toHaveTextContent("chat.conversationMode.askReminder");
    expect(hint.parentElement?.className).toMatch(/actionsRowCompact/);
    expect(
      screen.queryByTestId("conversation-mode-picker"),
    ).not.toBeInTheDocument();
  });

  it("hides the approval picker when HITL policy cannot be changed", () => {
    render(
      <MemoryRouter>
        <ChatInputActionsRow {...baseProps} onHitlPolicyChange={undefined} />
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByTestId("composer-plus"));
    expect(screen.queryByTestId("hitl-policy-picker")).not.toBeInTheDocument();
    expect(screen.getByText("快捷指令")).toBeInTheDocument();
  });

  it("filters models directly from the model button", async () => {
    const extraModels: ResolvedModel[] = [
      ...models,
      {
        provider_id: 2,
        provider_name: "Other",
        provider_kind: "openai",
        model: "other-model",
        name: "Other Model",
        context_window: 128_000,
      },
    ];
    render(
      <MemoryRouter>
        <ChatInputActionsRow {...baseProps} availableModels={extraModels} />
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByTestId("composer-model"));
    expect(
      await screen.findByText("Provider / Compact Model"),
    ).toBeInTheDocument();
    expect(screen.getByText("Other / Other Model")).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText("Search models"), {
      target: { value: "compact" },
    });
    expect(screen.getByText("Provider / Compact Model")).toBeInTheDocument();
    expect(screen.queryByText("Other / Other Model")).not.toBeInTheDocument();
  });

  it("shows a search box in the skill picker", async () => {
    render(
      <MemoryRouter>
        <ChatInputActionsRow
          {...baseProps}
          availableSkills={[
            {
              slug: "demo",
              name: "Demo skill",
              description: "A demo skill",
              enabled: true,
              kind: "builtin",
            },
          ]}
          onInsertSkillCommand={vi.fn()}
        />
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByTestId("composer-plus"));
    fireEvent.click(await screen.findByText("chat.skillPicker"));
    expect(
      await screen.findByPlaceholderText("Search skills"),
    ).toBeInTheDocument();
  });
});

function renderRow(overrides: Record<string, unknown> = {}) {
  const handlers = {
    onVoiceStart: vi.fn(),
    onVoiceStop: vi.fn(),
    onToggleVoice: vi.fn(),
  };
  const view = render(
    <MemoryRouter>
      <ChatInputActionsRow
        isMobile={false}
        isStreaming={false}
        canSend={false}
        text=""
        polishing={false}
        uploading={false}
        recording={false}
        transcribing={false}
        slashPickerGroups={null}
        slashMenuItems={[]}
        onSlashShortcutSelect={vi.fn()}
        onFolderSelect={vi.fn()}
        onFileSelect={vi.fn()}
        onNewChat={vi.fn()}
        onPolish={vi.fn()}
        onCancel={vi.fn()}
        onSubmit={vi.fn()}
        {...handlers}
        {...overrides}
      />
    </MemoryRouter>,
  );
  const mic = view.container
    .querySelector("svg.lucide-mic")
    ?.closest("button") as HTMLButtonElement;
  return { ...view, ...handlers, mic };
}

describe("ChatInputActionsRow voice button", () => {
  it("switches from click to hold using the adjacent mode menu and handles keyboard release", () => {
    const { mic, onVoiceStart, onVoiceStop } = renderRow();
    fireEvent.click(screen.getByTestId("composer-voice"));
    fireEvent.click(screen.getByText("按住说话"));
    fireEvent.keyDown(mic, { key: " " });
    fireEvent.keyUp(mic, { key: " " });
    expect(onVoiceStart).toHaveBeenCalledTimes(1);
    expect(onVoiceStop).toHaveBeenCalledTimes(1);
  });

  it("dictates while held down when realtime STT is on", () => {
    const { mic, onVoiceStart, onVoiceStop, onToggleVoice } = renderRow({
      voiceHoldToTalk: true,
    });

    fireEvent.pointerDown(mic);
    expect(onVoiceStart).toHaveBeenCalledTimes(1);

    fireEvent.pointerUp(mic);
    expect(onVoiceStop).toHaveBeenCalledTimes(1);

    // A plain click must not toggle the recorder in hold-to-talk mode.
    fireEvent.click(mic);
    expect(onToggleVoice).not.toHaveBeenCalled();
    expect(onVoiceStart).toHaveBeenCalledTimes(1);
  });

  it("finishes when the pointer slides off the button", () => {
    const { mic, onVoiceStop } = renderRow({ voiceHoldToTalk: true });

    fireEvent.pointerDown(mic);
    fireEvent.pointerLeave(mic);
    fireEvent.pointerUp(mic);

    expect(onVoiceStop).toHaveBeenCalledTimes(1);
  });

  it("keeps click-to-toggle when realtime STT is off", () => {
    const { mic, onToggleVoice, onVoiceStart } = renderRow();

    fireEvent.click(mic);
    expect(onToggleVoice).toHaveBeenCalledTimes(1);

    fireEvent.pointerDown(mic);
    expect(onVoiceStart).not.toHaveBeenCalled();
  });

  it("stays available while a reply is still streaming", () => {
    const { mic } = renderRow({ voiceHoldToTalk: true, isStreaming: true });

    expect(mic).not.toBeDisabled();
  });
});
