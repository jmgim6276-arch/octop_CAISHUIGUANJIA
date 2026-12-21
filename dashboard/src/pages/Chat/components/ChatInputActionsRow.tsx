import {
  type ReactNode,
  type KeyboardEvent,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import {
  ListPlus,
  ArrowUp,
  ChevronDown,
  UsersRound,
  AtSign,
  SlidersHorizontal,
  Square,
  MessageSquarePlus,
  Paperclip,
  FileUp,
  FolderUp,
  Zap,
  Link2,
  Sparkles,
  Wand2,
  Mic,
  CircleDot,
  Play,
  Loader2,
  Cpu,
  Brain,
  GraduationCap,
  BookOpen,
  Bot,
  Plus,
  Check,
  ChevronLeft,
  ChevronRight,
  Route,
  Info,
  Search,
} from "lucide-react";
import { Tooltip, Popover } from "antd";
import { message } from "@/utils/antdMessage";
import type { ResolvedModel } from "../../../api/types";
import type { KnowledgeBase } from "../../../api/modules/knowledgeBases";
import type { SkillSpec } from "../../Agent/Skills/useSkills";
import type { ChatAgentOption } from "./ExpertAgentAvatar";
import type { AgentSubagentSummary } from "../../../api/modules/subagents";
import {
  modelOptionLabel,
  modelOptionValue,
} from "../../../utils/modelOptions";
import { customProviderLogo, getProviderLogo } from "../../../assets/providers";
import { moveComposerFocus } from "./ChatInputPickerFocus";
import ContextWindowRing from "./ContextWindowRing";
import SkillPickerPopover from "./SkillPickerPopover";
import ExpertPickerPopover from "./ExpertPickerPopover";
import SubagentPickerPopover from "./SubagentPickerPopover";
import ConnectorPickerPopover from "./ConnectorPickerPopover";
import KnowledgePickerPopover from "./KnowledgePickerPopover";
import {
  ConversationModeMenu,
  conversationModeIcon,
} from "./ConversationModePicker";
import HitlPolicyPicker from "./HitlPolicyPicker";
import SlashCommandMenu from "./SlashCommandMenu";
import type { SlashMenuGroup } from "../../../utils/slashCategories";
import type { SlashMenuItem } from "../hooks/useSlashMentionInput";
import type { HitlSessionPolicy } from "../utils/hitlSessionPolicy";
import { SHORTCUT_ICON_TONE_CLASS } from "../utils/slashShortcutStyles";
import { isSttAvailable } from "../../../hooks/useVoiceInput";
import { parseSkillSlugsInText } from "../utils/skillSlash";
import { useSkillDisplayName } from "../../Agent/Skills/skillDisplayNames";
import {
  mentionedExpertIds,
  mentionedSubagentSlugs,
} from "../utils/expertMention";
import styles from "../index.module.less";

/** Picker opened from the composer plus menu. */
type CompactPickerKey =
  | "mode"
  | "upload"
  | "shortcut"
  | "connector"
  | "knowledge"
  | "skill"
  | "expert"
  | "subagent";

function resolveModelLogo(model: {
  provider_name: string;
  provider_kind: string;
}): string {
  const name = model.provider_name;
  const slug = name.toLowerCase().replace(/\s+/g, "-");
  return (
    getProviderLogo(name) ??
    getProviderLogo(name.toLowerCase()) ??
    getProviderLogo(slug) ??
    getProviderLogo(model.provider_kind) ??
    customProviderLogo
  );
}

// These browser APIs never change at runtime — compute once.
const _sttAvailable = isSttAvailable();
type ToolbarPanel = "plus" | "model" | "voice" | "agent";

function PlusMenuCount({
  count,
  className,
}: {
  count: number;
  className?: string;
}) {
  if (count <= 0) return null;
  return (
    <span
      className={`${styles.mobileOverflowItemCount}${
        className ? ` ${className}` : ""
      }`}
    >
      <span className={styles.mobileOverflowItemCountText}>{count}</span>
    </span>
  );
}

interface ChatInputActionsRowProps {
  isMobile: boolean;
  isStreaming: boolean;
  /** Team host room — stop control uses clearer wording. */
  isTeam?: boolean;
  disabled?: boolean;
  canSend: boolean;
  text: string;
  polishing: boolean;
  uploading: boolean;
  recording: boolean;
  transcribing: boolean;
  /** Realtime STT streams while held down, so the mic is press-and-hold. */
  voiceHoldToTalk?: boolean;
  onVoiceStart?: () => void;
  onVoiceStop?: () => void;
  browserRecording?: boolean;
  browserReplayBusy?: boolean;
  browserLastRecordingId?: string | null;
  onStartBrowserRecording?: () => void;
  onStopBrowserRecording?: () => void;
  onReplayBrowserRecording?: () => void;
  agentId?: string | null;
  threadId?: string | null;
  contextUsedTokens?: number | null;
  modelCapacity?: number | null;
  contextMaxTokens?: number;
  decisionSaved?: number;
  availableModels?: ResolvedModel[];
  selectedModel?: string | null;
  defaultModel?: string | null;
  onModelChange?: (model: string | null) => void;
  reasoningMode?: "auto" | "enabled" | "disabled";
  reasoningEffort?: string | null;
  onReasoningChange?: (
    mode: "auto" | "enabled" | "disabled",
    effort: string | null,
  ) => void;
  conversationMode?: "ask" | "plan" | "craft";
  onConversationModeChange?: (mode: "ask" | "plan" | "craft") => void;
  hitlPolicy?: HitlSessionPolicy;
  onHitlPolicyChange?: (policy: HitlSessionPolicy) => void;
  availableConnectors?: {
    mcp_server_name: string;
    label: string;
    kind: string;
  }[];
  selectedConnectors?: string[];
  onConnectorsChange?: (names: string[]) => void;
  availableKnowledgeBases?: KnowledgeBase[];
  selectedKnowledgeBaseIds?: string[];
  onKnowledgeBaseIdsChange?: (ids: string[]) => void;
  availableSkills?: SkillSpec[];
  onInsertSkillCommand?: (slug: string) => void;
  customerControl?: ReactNode;
  workbench?: boolean;
  workspaceActions?: ReactNode;
  onSwitchAgent?: (agentId: string) => void;
  switchableAgents?: ChatAgentOption[];
  availableExperts?: ChatAgentOption[];
  onInsertExpertMention?: (agent: ChatAgentOption) => void;
  availableSubagents?: AgentSubagentSummary[];
  onInsertSubagentMention?: (subagent: AgentSubagentSummary) => void;
  slashPickerGroups: SlashMenuGroup<SlashMenuItem>[] | null;
  slashMenuItems: SlashMenuItem[];
  onSlashShortcutSelect: (command: string) => void;
  onFileSelect: () => void;
  onFolderSelect: () => void;
  onNewChat: () => void;
  onPolish: () => void;
  onToggleVoice: () => void;
  onCancel: () => void;
  onSubmit: () => void;
}

export default function ChatInputActionsRow({
  isMobile,
  isStreaming,
  isTeam = false,
  disabled,
  canSend,
  text,
  polishing,
  uploading,
  recording,
  transcribing,
  voiceHoldToTalk = false,
  onVoiceStart,
  onVoiceStop,
  browserRecording = false,
  browserReplayBusy = false,
  browserLastRecordingId = null,
  onStartBrowserRecording,
  onStopBrowserRecording,
  onReplayBrowserRecording,
  agentId,
  threadId,
  contextUsedTokens = null,
  decisionSaved = 0,
  modelCapacity,
  contextMaxTokens = 128_000,
  availableModels,
  selectedModel,
  defaultModel,
  onModelChange,
  reasoningMode = "auto",
  reasoningEffort = null,
  onReasoningChange,
  conversationMode = "craft",
  onConversationModeChange,
  hitlPolicy,
  onHitlPolicyChange,
  availableConnectors,
  selectedConnectors = [],
  onConnectorsChange,
  availableKnowledgeBases,
  selectedKnowledgeBaseIds = [],
  onKnowledgeBaseIdsChange,
  availableSkills,
  onInsertSkillCommand,
  customerControl,
  workbench,
  workspaceActions,
  onSwitchAgent,
  switchableAgents,
  availableExperts,
  onInsertExpertMention,
  availableSubagents,
  onInsertSubagentMention,
  slashPickerGroups,
  slashMenuItems,
  onSlashShortcutSelect,
  onFileSelect,
  onFolderSelect,
  onNewChat,
  onPolish,
  onToggleVoice,
  onCancel,
  onSubmit,
}: ChatInputActionsRowProps) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const remoteManaged = Boolean(agentId?.startsWith("bridge:"));
  const skillDisplayName = useSkillDisplayName();
  const actionsRowRef = useRef<HTMLDivElement | null>(null);
  const voiceHeldRef = useRef(false);
  const [panel, setPanel] = useState<ToolbarPanel | null>(null);
  const [modelQuery, setModelQuery] = useState("");
  const panelRef = useRef<HTMLDivElement>(null);
  const returnItem = useRef<CompactPickerKey | null>(null);
  const [voiceMode, setVoiceMode] = useState<"click" | "hold" | null>(null);
  const holdToTalk = voiceMode ? voiceMode === "hold" : voiceHoldToTalk;
  const dictating = recording || transcribing;
  const [reasoningModelRef, setReasoningModelRef] = useState<string | null>(
    null,
  );

  // Press-and-hold dictation: start on pointerdown, finish on release or when
  // the pointer slides off the button (also covers touch cancel).
  const handleVoicePressStart = () => {
    if (voiceHeldRef.current) return;
    voiceHeldRef.current = true;
    onVoiceStart?.();
  };

  const handleVoicePressEnd = () => {
    if (!voiceHeldRef.current) return;
    voiceHeldRef.current = false;
    onVoiceStop?.();
  };
  const [compactPicker, setCompactPicker] = useState<CompactPickerKey | null>(
    null,
  );
  const showModelPicker = Boolean(onModelChange);
  const switchAgent = Boolean(onSwitchAgent && switchableAgents?.length);
  const allowWriteTools = conversationMode === "craft";
  const showConnectorPicker = Boolean(
    allowWriteTools && availableConnectors && onConnectorsChange,
  );
  const showKnowledgePicker = Boolean(
    availableKnowledgeBases && onKnowledgeBaseIdsChange,
  );
  const showSkillPicker = Boolean(
    allowWriteTools && availableSkills && onInsertSkillCommand,
  );
  const showExpertPicker = Boolean(
    allowWriteTools &&
      availableExperts &&
      onInsertExpertMention &&
      availableExperts.length > 0,
  );
  const showSubagentPicker = Boolean(
    allowWriteTools &&
      availableSubagents &&
      onInsertSubagentMention &&
      availableSubagents.length > 0,
  );
  const mentionedExperts = mentionedExpertIds(text, availableExperts ?? []);
  const mentionedSubagents = mentionedSubagentSlugs(
    text,
    availableSubagents ?? [],
  );
  const skillTokenRefs = useMemo(
    () =>
      (availableSkills ?? []).map((skill) => ({
        slug: skill.slug,
        label: skillDisplayName(skill),
        emoji: skill.emoji,
      })),
    [availableSkills, skillDisplayName],
  );
  const activeSkillSlugs = parseSkillSlugsInText(text, skillTokenRefs);
  const showModePicker = Boolean(onConversationModeChange);
  const overflowBadgeCount =
    selectedConnectors.length +
    selectedKnowledgeBaseIds.length +
    activeSkillSlugs.length +
    (switchAgent ? mentionedExperts.length : 0) +
    mentionedSubagents.length;

  const closeCompactPicker = () => {
    returnItem.current = compactPicker;
    setCompactPicker(null);
  };

  const showPanel = (next: ToolbarPanel | null) => {
    returnItem.current = null;
    setCompactPicker(null);
    setReasoningModelRef(null);
    setModelQuery("");
    setPanel(next);
  };

  const closePlusMenu = () => showPanel(null);
  const openCompactPicker = (key: CompactPickerKey) => setCompactPicker(key);

  // Both pointer and keyboard users return to the same option after going back.
  useEffect(() => {
    if (!panel) return;
    const frame = requestAnimationFrame(() => {
      const target = returnItem.current;
      returnItem.current = null;
      const root = panelRef.current;
      if (!root) return;
      const focusable =
        target &&
        root.querySelector<HTMLButtonElement>('[data-picker="' + target + '"]');
      (
        focusable ||
        root.querySelector<HTMLElement>(
          "input:not(:disabled), button:not(:disabled):not([data-back])",
        )
      )?.focus({ preventScroll: true });
    });
    return () => cancelAnimationFrame(frame);
  }, [panel, compactPicker, reasoningModelRef]);

  const onPanelKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      if (reasoningModelRef) setReasoningModelRef(null);
      else if (compactPicker) closeCompactPicker();
      else {
        closePlusMenu();
        actionsRowRef.current
          ?.querySelector<HTMLButtonElement>('[data-trigger="' + panel + '"]')
          ?.focus();
      }
      return;
    }
    moveComposerFocus(event);
  };
  const handleExpertSelect = (agent: ChatAgentOption) => {
    onInsertExpertMention?.(agent);
    closePlusMenu();
  };

  const handleSubagentSelect = (subagent: AgentSubagentSummary) => {
    onInsertSubagentMention?.(subagent);
    closePlusMenu();
  };

  const compactPickerTitle: Record<CompactPickerKey, string> = {
    mode: t("chat.conversationMode.picker"),
    upload: t("chat.composerAttach", "添加附件"),
    shortcut: t("shortcut.title", "快捷指令"),
    connector: t("connectors.chatPicker"),
    knowledge: t("chat.knowledgePicker"),
    skill: t("chat.skillPicker"),
    expert: t("chat.composerMention", "提及专家"),
    subagent: t("chat.subagentPicker"),
  };

  const reasoningModel = availableModels?.find(
    (model) => modelOptionValue(model) === reasoningModelRef,
  );
  const reasoningModelCapability = reasoningModel?.reasoning_config;

  const reasoningModeLabel = (mode: "auto" | "enabled" | "disabled") =>
    mode === "auto"
      ? t("chat.reasoningAuto", "自动")
      : mode === "enabled"
      ? t("chat.reasoningEnabled", "开启")
      : t("chat.reasoningDisabled", "关闭");

  const effectiveModel = selectedModel || defaultModel;
  const selectedModelTriggerLabel = effectiveModel
    ? modelOptionLabel(
        availableModels?.find(
          (m) => modelOptionValue(m) === effectiveModel,
        ) ?? {
          provider_name: effectiveModel.split("/")[0] || "",
          model: effectiveModel.split("/").slice(1).join("/") || effectiveModel,
        },
      )
    : t("chat.modelAuto", "Auto");

  const modelQueryNormalized = modelQuery.trim().toLowerCase();
  const filteredModels = (availableModels ?? []).filter((model) => {
    if (!modelQueryNormalized) return true;
    return (
      modelOptionLabel(model).toLowerCase().includes(modelQueryNormalized) ||
      model.model.toLowerCase().includes(modelQueryNormalized) ||
      model.provider_name.toLowerCase().includes(modelQueryNormalized)
    );
  });
  const autoLabel = t("chat.modelAuto", "Auto");
  const autoHint = t("chat.modelAutoHint", "Use agent default");
  const showAutoModel = !modelQueryNormalized
    ? true
    : autoLabel.toLowerCase().includes(modelQueryNormalized) ||
      autoHint.toLowerCase().includes(modelQueryNormalized);

  const reasoningSummary = (model: ResolvedModel, active: boolean) => {
    const capability = model.reasoning_config;
    if (!capability) return null;
    if (capability.adapter === "status_only") {
      return t("chat.reasoningAlways", "始终推理");
    }
    if (active) {
      return reasoningEffort || reasoningModeLabel(reasoningMode);
    }
    return (
      capability.default_effort ||
      reasoningModeLabel(capability.default_mode || "auto")
    );
  };

  const openModelReasoning = (modelRef: string) => {
    if (selectedModel !== modelRef) onModelChange?.(modelRef);
    setReasoningModelRef(modelRef);
  };

  const reasoningMenu = reasoningModelCapability ? (
    <div className={styles.reasoningMenuPanel}>
      <div className={styles.reasoningMenuHeader}>
        <button
          type="button"
          className={styles.reasoningMenuBack}
          onClick={() => setReasoningModelRef(null)}
          aria-label={t("common.back", "返回")}
        >
          <ChevronLeft size={16} />
        </button>
        <Tooltip
          title={reasoningModel ? modelOptionLabel(reasoningModel) : ""}
          mouseEnterDelay={0.4}
        >
          <span>{reasoningModel ? modelOptionLabel(reasoningModel) : ""}</span>
        </Tooltip>
      </div>
      {reasoningModelCapability.adapter === "status_only" ? (
        <div className={styles.reasoningStatusRow}>
          <Brain size={16} />
          <span>{t("chat.reasoningAlways", "始终推理")}</span>
          <Check size={16} />
        </div>
      ) : (
        <>
          <div className={styles.reasoningMenuSectionLabel}>
            {t("chat.reasoningMode", "思考模式")}
          </div>
          {(reasoningModelCapability.toggle
            ? (["auto", "enabled", "disabled"] as const)
            : (["auto", "enabled"] as const)
          ).map((mode) => (
            <button
              key={mode}
              type="button"
              className={`${styles.reasoningMenuChoice} ${
                reasoningMode === mode ? styles.reasoningMenuChoiceActive : ""
              }`}
              onClick={() => onReasoningChange?.(mode, reasoningEffort)}
            >
              <span>{reasoningModeLabel(mode)}</span>
              {reasoningMode === mode && <Check size={16} />}
            </button>
          ))}
          {reasoningModelCapability.efforts.length > 0 && (
            <>
              <div className={styles.reasoningMenuDivider} />
              <div className={styles.reasoningMenuSectionLabel}>
                {t("chat.reasoningEffort", "思考强度")}
              </div>
              {reasoningModelCapability.efforts.map((effort) => (
                <button
                  key={effort}
                  type="button"
                  className={`${styles.reasoningMenuChoice} ${
                    reasoningEffort === effort
                      ? styles.reasoningMenuChoiceActive
                      : ""
                  }`}
                  onClick={() =>
                    onReasoningChange?.(
                      reasoningMode === "disabled" ? "enabled" : reasoningMode,
                      effort,
                    )
                  }
                >
                  <span>{effort}</span>
                  {reasoningEffort === effort && <Check size={16} />}
                </button>
              ))}
            </>
          )}
        </>
      )}
    </div>
  ) : null;

  const modelMenu = (
    <div className={styles.modelPickerPanel}>
      {!reasoningMenu && (
        <div className={styles.modelMenuColumn}>
          <div className={styles.skillPickerSearch}>
            <input
              type="search"
              className={styles.skillPickerSearchInput}
              placeholder={t("chat.modelPickerSearch", "Search models")}
              value={modelQuery}
              onChange={(event) => setModelQuery(event.target.value)}
            />
            <Search
              size={15}
              className={styles.skillPickerSearchIcon}
              aria-hidden
            />
          </div>
          <div className={styles.modelMenu}>
            {showAutoModel ? (
              <button
                type="button"
                className={`${styles.modelMenuItem} ${
                  !selectedModel ? styles.modelMenuItemActive : ""
                }`}
                onClick={() => {
                  onModelChange?.(null);
                  closePlusMenu();
                }}
              >
                <span className={styles.modelMenuTitle}>
                  <Route size={16} aria-hidden />
                  <span className={styles.modelMenuLabel}>{autoLabel}</span>
                </span>
                <span className={styles.modelMenuHint}>{autoHint}</span>
              </button>
            ) : null}
            {filteredModels.map((model) => {
              const value = modelOptionValue(model);
              const active = selectedModel === value;
              const capability = model.reasoning_config;
              const summary = reasoningSummary(model, active);
              return (
                <div
                  key={value}
                  className={`${styles.modelMenuRow} ${
                    active ? styles.modelMenuItemActive : ""
                  }`}
                >
                  <button
                    type="button"
                    className={styles.modelMenuSelect}
                    onClick={() => {
                      onModelChange?.(active ? null : value);
                      closePlusMenu();
                    }}
                  >
                    <img
                      src={resolveModelLogo(model)}
                      alt=""
                      className={styles.modelMenuIcon}
                    />
                    <Tooltip
                      title={modelOptionLabel(model)}
                      mouseEnterDelay={0.4}
                      placement="top"
                    >
                      <span className={styles.modelMenuLabel}>
                        {modelOptionLabel(model)}
                      </span>
                    </Tooltip>
                  </button>
                  {capability && onReasoningChange && (
                    <button
                      type="button"
                      className={styles.modelMenuReasoning}
                      onClick={() => openModelReasoning(value)}
                      aria-label={`${modelOptionLabel(model)} ${t(
                        "chat.reasoningMode",
                        "思考模式",
                      )}`}
                    >
                      <Brain size={14} />
                      {summary && <span>{summary}</span>}
                      {capability.adapter !== "status_only" && (
                        <ChevronRight size={15} />
                      )}
                    </button>
                  )}
                </div>
              );
            })}
            {!showAutoModel && filteredModels.length === 0 ? (
              <div className={styles.skillPickerEmpty}>
                {t("chat.modelPickerEmpty", "No matching models")}
              </div>
            ) : null}
          </div>
          <div className={styles.modelMenuDivider} />
          <button
            type="button"
            className={`${styles.modelMenuFooter} ${
              remoteManaged ? styles.modelMenuFooterMuted : ""
            }`}
            onClick={() => {
              if (remoteManaged) {
                message.info(t("chat.remoteExpert.manageToast"));
                return;
              }
              closePlusMenu();
              navigate("/admin/models");
            }}
          >
            {remoteManaged ? (
              <Info size={15} aria-hidden />
            ) : (
              <Cpu size={15} aria-hidden />
            )}
            <span>
              {remoteManaged
                ? t("chat.remoteExpert.manageOnPeer")
                : t("chat.modelPickerManage")}
            </span>
          </button>
        </div>
      )}
      {reasoningMenu}
    </div>
  );

  const shortcutMenu = (
    <div className={styles.shortcutPickerPanel}>
      <div className={styles.skillPickerList}>
        <SlashCommandMenu
          groups={slashPickerGroups}
          flatItems={slashMenuItems}
          activeIndex={-1}
          disabled={isStreaming || disabled}
          variant="popover"
          itemsGridClassName={styles.slashMenuGrid}
          itemClassName={styles.slashPickerItem}
          activeClassName=""
          categoryClassName={styles.slashMenuCategory}
          labelClassName={styles.skillPickerText}
          nameClassName={styles.skillPickerName}
          cmdClassName={styles.skillPickerDesc}
          iconWrapClassName={(tone) =>
            `${styles.shortcutPickerIcon} ${
              SHORTCUT_ICON_TONE_CLASS[tone] ?? styles.shortcutPickerIconBlue
            }`
          }
          onSelect={(command) => {
            closePlusMenu();
            onSlashShortcutSelect(command);
          }}
          onHover={() => undefined}
        />
      </div>
    </div>
  );

  const ModeIcon = conversationModeIcon(conversationMode);

  const pickerItem = (key: CompactPickerKey, icon: ReactNode, count = 0) => (
    <button
      type="button"
      className={styles.mobileOverflowItem}
      onClick={() => openCompactPicker(key)}
      data-picker={key}
      disabled={key === "upload" && uploading}
    >
      <span className={styles.mobileOverflowItemMain}>
        {icon}
        <span>{compactPickerTitle[key]}</span>
        <PlusMenuCount count={count} />
      </span>
      <span className={styles.mobileOverflowItemMeta}>
        {key === "mode" && (
          <span className={styles.mobileOverflowItemMetaLabel}>
            {t("chat.conversationMode." + conversationMode)}
          </span>
        )}
        <ChevronRight size={16} />
      </span>
    </button>
  );

  const renderPlusMenu = () => (
    <div className={styles.mobileOverflowMenu}>
      {pickerItem("upload", <Paperclip size={16} />)}
      {!isStreaming && pickerItem("shortcut", <Zap size={16} />)}
      {showModePicker && pickerItem("mode", <SlidersHorizontal size={16} />)}
      {showConnectorPicker &&
        pickerItem("connector", <Link2 size={16} />, selectedConnectors.length)}
      {showKnowledgePicker &&
        pickerItem(
          "knowledge",
          <BookOpen size={16} />,
          selectedKnowledgeBaseIds.length,
        )}
      {showSkillPicker &&
        pickerItem("skill", <Sparkles size={16} />, activeSkillSlugs.length)}
      {showExpertPicker &&
        switchAgent &&
        pickerItem("expert", <AtSign size={16} />, mentionedExperts.length)}
      {showSubagentPicker &&
        pickerItem("subagent", <Bot size={16} />, mentionedSubagents.length)}
      {workspaceActions && (
        <div className={styles.composerMoreActions} onClick={closePlusMenu}>
          {workspaceActions}
        </div>
      )}
      <div className={styles.composerMoreActions}>
        <Tooltip title={t("chatWelcome.newChat")} mouseEnterDelay={0.4}>
          <button
            className={styles.newChatBtn}
            type="button"
            aria-label={t("chatWelcome.newChat")}
            onClick={() => {
              closePlusMenu();
              onNewChat();
            }}
          >
            <MessageSquarePlus size={16} strokeWidth={1.75} />
          </button>
        </Tooltip>
        {onHitlPolicyChange && (
          <HitlPolicyPicker
            policy={hitlPolicy ?? { mode: "ask" }}
            onChange={onHitlPolicyChange}
          />
        )}
        {(onStartBrowserRecording || onStopBrowserRecording) && (
          <Tooltip
            title={
              browserRecording
                ? t("browser.recordReplay.stop", "停止浏览器录制")
                : t("browser.recordReplay.start", "开始浏览器录制")
            }
            mouseEnterDelay={0.4}
          >
            <button
              className={`${styles.secondaryBtn} ${
                browserRecording ? styles.secondaryBtnRecording : ""
              }`}
              type="button"
              disabled={disabled || browserReplayBusy}
              aria-label={
                browserRecording
                  ? t("browser.recordReplay.stop", "停止浏览器录制")
                  : t("browser.recordReplay.start", "开始浏览器录制")
              }
              onClick={() => {
                closePlusMenu();
                (browserRecording
                  ? onStopBrowserRecording
                  : onStartBrowserRecording)?.();
              }}
            >
              {browserRecording ? (
                <Square size={15} />
              ) : (
                <CircleDot size={16} />
              )}
            </button>
          </Tooltip>
        )}
        {onReplayBrowserRecording && (
          <Tooltip
            title={
              browserLastRecordingId
                ? t("browser.recordReplay.replay", "回放最近一次浏览器录制")
                : t(
                    "browser.recordReplay.noRecording",
                    "请先完成一次浏览器录制",
                  )
            }
            mouseEnterDelay={0.4}
          >
            <button
              className={`${styles.secondaryBtn} ${
                browserReplayBusy ? styles.secondaryBtnActive : ""
              }`}
              type="button"
              disabled={
                disabled ||
                browserRecording ||
                browserReplayBusy ||
                !browserLastRecordingId
              }
              aria-label={t(
                "browser.recordReplay.replay",
                "回放最近一次浏览器录制",
              )}
              onClick={() => {
                closePlusMenu();
                onReplayBrowserRecording();
              }}
            >
              {browserReplayBusy ? (
                <Loader2 size={16} className={styles.spinIcon} />
              ) : (
                <Play size={16} />
              )}
            </button>
          </Tooltip>
        )}
        <ContextWindowRing
          usedTokens={contextUsedTokens}
          usageEstimated={contextUsedTokens == null}
          modelCapacity={modelCapacity}
          maxTokens={contextMaxTokens}
          agentId={agentId}
          threadId={threadId}
          selectedConnectors={selectedConnectors}
          isMobile={isMobile}
          decisionSaved={decisionSaved}
        />
      </div>
    </div>
  );

  const renderCompactPickerContent = () => {
    switch (compactPicker) {
      case "mode":
        return (
          <ConversationModeMenu
            conversationMode={conversationMode}
            onChange={(mode) => {
              onConversationModeChange?.(mode);
              closePlusMenu();
            }}
          />
        );
      case "upload":
        return (
          <div className={styles.mobileOverflowMenu} role="menu">
            <button
              type="button"
              role="menuitem"
              className={styles.mobileOverflowItem}
              onClick={() => {
                closePlusMenu();
                onFileSelect();
              }}
            >
              <span className={styles.mobileOverflowItemMain}>
                <FileUp size={16} />
                <span>{t("upload.files", "Files")}</span>
              </span>
            </button>
            <button
              type="button"
              role="menuitem"
              className={styles.mobileOverflowItem}
              onClick={() => {
                closePlusMenu();
                onFolderSelect();
              }}
            >
              <span className={styles.mobileOverflowItemMain}>
                <FolderUp size={16} />
                <span>{t("upload.folder", "Folder")}</span>
              </span>
            </button>
          </div>
        );
      case "shortcut":
        return shortcutMenu;
      case "connector":
        return (
          <ConnectorPickerPopover
            connectors={availableConnectors ?? []}
            selectedConnectors={selectedConnectors}
            onConnectorsChange={onConnectorsChange!}
            onNavigateAway={closePlusMenu}
          />
        );
      case "knowledge":
        return (
          <KnowledgePickerPopover
            knowledgeBases={availableKnowledgeBases ?? []}
            selectedKnowledgeBaseIds={selectedKnowledgeBaseIds}
            onKnowledgeBaseIdsChange={onKnowledgeBaseIdsChange!}
            onNavigateAway={closePlusMenu}
            remoteManaged={remoteManaged}
          />
        );
      case "skill":
        return (
          <SkillPickerPopover
            skills={availableSkills ?? []}
            activeSlugs={activeSkillSlugs}
            onSelectSkill={(slug) => {
              onInsertSkillCommand?.(slug);
              closePlusMenu();
            }}
            onNavigateAway={closePlusMenu}
            remoteManaged={remoteManaged}
          />
        );
      case "expert":
        return (
          <ExpertPickerPopover
            agents={availableExperts ?? []}
            selectedAgentIds={mentionedExperts}
            onSelect={handleExpertSelect}
            onNavigateAway={closePlusMenu}
            remoteManaged={remoteManaged}
          />
        );
      case "subagent":
        return (
          <SubagentPickerPopover
            subagents={availableSubagents ?? []}
            selectedSlugs={mentionedSubagents}
            onSelect={handleSubagentSelect}
            onNavigateAway={closePlusMenu}
            remoteManaged={remoteManaged}
          />
        );
      default:
        return null;
    }
  };

  const voiceLabel = !_sttAvailable
    ? t("voice.sttNotAvailable", "此设备不支持语音输入（需要 HTTPS）")
    : transcribing
    ? t("voice.transcribing", "识别中…")
    : holdToTalk
    ? recording
      ? t("voice.releaseToStop", "松开结束")
      : t("voice.holdToTalk", "按住说话")
    : recording
    ? t("voice.stopRecording", "停止录音")
    : t("voice.startRecording", "语音输入");

  const selectedAgent = switchableAgents?.find(
    (agent) => agent.agent_id === agentId,
  );
  const agentLabel = switchAgent
    ? t("chat.composerAgent", "选择专家或团队") +
      (selectedAgent ? " · " + selectedAgent.name : "")
    : compactPickerTitle.expert;

  const trigger = (
    key: ToolbarPanel,
    label: string,
    icon: ReactNode,
    content: ReactNode,
    active = false,
  ) => (
    <Popover
      trigger="click"
      placement={key === "plus" || key === "agent" ? "topLeft" : "topRight"}
      arrow={false}
      destroyOnHidden
      open={panel === key}
      onOpenChange={(open) => {
        if (open) showPanel(key);
        else if (panel === key) closePlusMenu();
      }}
      overlayClassName={styles.plusMenuPopover}
      content={
        <div
          role="dialog"
          aria-label={label}
          ref={panel === key ? panelRef : undefined}
          className={styles.plusFlyout}
          onKeyDown={onPanelKey}
        >
          {key === "plus" && !compactPicker ? (
            <div className={styles.plusFlyoutMenu}>{renderPlusMenu()}</div>
          ) : (
            <div
              className={styles.plusFlyoutPanelInPlace}
              data-testid={"composer-" + key + "-panel"}
            >
              {key === "plus" && compactPicker && (
                <button
                  type="button"
                  className={styles.compactPickerBack}
                  onClick={closeCompactPicker}
                  data-back
                >
                  <ChevronLeft size={16} />
                  <span>{compactPickerTitle[compactPicker]}</span>
                </button>
              )}
              <div className={styles.plusFlyoutPanelBody}>{content}</div>
            </div>
          )}
        </div>
      }
    >
      <Tooltip title={label} mouseEnterDelay={0.4}>
        <button
          className={[
            styles.secondaryBtn,
            (active || panel === key) && styles.secondaryBtnActive,
            key === "voice" && styles.voiceModeBtn,
            key === "plus" && browserRecording && styles.secondaryBtnRecording,
          ]
            .filter(Boolean)
            .join(" ")}
          type="button"
          data-trigger={key}
          data-testid={"composer-" + key}
          aria-label={label}
          aria-haspopup="dialog"
          aria-expanded={panel === key}
          disabled={
            dictating ||
            (key === "voice" && (!_sttAvailable || disabled)) ||
            (key === "agent" && (disabled || uploading))
          }
        >
          {icon}
        </button>
      </Tooltip>
    </Popover>
  );

  return (
    <div
      ref={actionsRowRef}
      className={[
        styles.actionsRow,
        styles.composerToolbar,
        isMobile && styles.actionsRowCompact,
      ]
        .filter(Boolean)
        .join(" ")}
    >
      <div className={styles.secondaryActions}>
        {trigger(
          "plus",
          t("chat.composerMore", "更多工具"),
          <>
            <Plus size={17} />
            {overflowBadgeCount > 0 && (
              <span className={styles.toolbarBadge}>{overflowBadgeCount}</span>
            )}
          </>,
          renderCompactPickerContent(),
          overflowBadgeCount > 0 || conversationMode !== "craft",
        )}
        {(switchAgent || showExpertPicker) &&
          trigger(
            "agent",
            agentLabel,
            isTeam ? <UsersRound size={17} /> : <GraduationCap size={18} />,
            <ExpertPickerPopover
              agents={(switchAgent ? switchableAgents : availableExperts) ?? []}
              selectedAgentIds={
                switchAgent ? (agentId ? [agentId] : []) : mentionedExperts
              }
              onSelect={(agent) => {
                if (!switchAgent) return handleExpertSelect(agent);
                closePlusMenu();
                if (workbench || agent.agent_id !== agentId)
                  onSwitchAgent?.(agent.agent_id);
              }}
              onNavigateAway={closePlusMenu}
              remoteManaged={remoteManaged}
            />,
            switchAgent
              ? !workbench && Boolean(selectedAgent)
              : mentionedExperts.length > 0,
          )}
        {customerControl && (
          <fieldset
            className={styles.customerAction}
            disabled={dictating || uploading}
          >
            {customerControl}
          </fieldset>
        )}
      </div>
      {conversationMode !== "craft" ? (
        <p className={styles.modeHint} data-testid="conversation-mode-hint">
          <ModeIcon size={14} aria-hidden />
          <span>
            {t("chat.conversationMode." + conversationMode + "Reminder")}
          </span>
        </p>
      ) : null}
      <div className={styles.inputActions}>
        <Tooltip title={t("chat.polish.tooltip")} mouseEnterDelay={0.4}>
          <button
            className={styles.secondaryBtn}
            onClick={onPolish}
            type="button"
            aria-label={t("chat.polish.tooltip")}
            disabled={
              !text.trim() ||
              polishing ||
              isStreaming ||
              disabled ||
              !agentId ||
              dictating
            }
          >
            <Wand2
              size={16}
              className={polishing ? styles.spinIcon : undefined}
            />
          </button>
        </Tooltip>
        {showModelPicker &&
          trigger(
            "model",
            t("chat.selectModel", "Model") + " · " + selectedModelTriggerLabel,
            <Cpu size={17} />,
            modelMenu,
            !workbench && !!selectedModel,
          )}
        <div className={styles.voicePair}>
          <Tooltip title={voiceLabel} mouseEnterDelay={0.4}>
            <button
              className={`${styles.secondaryBtn} ${
                recording || transcribing ? styles.secondaryBtnActive : ""
              }`}
              type="button"
              aria-pressed={recording}
              aria-label={voiceLabel}
              onKeyDown={
                holdToTalk
                  ? (event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        if (!event.repeat) handleVoicePressStart();
                      }
                    }
                  : undefined
              }
              onKeyUp={
                holdToTalk
                  ? (event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        handleVoicePressEnd();
                      }
                    }
                  : undefined
              }
              onBlur={holdToTalk ? handleVoicePressEnd : undefined}
              // Dictation only fills the composer, so it stays available while a
              // reply is still streaming.
              disabled={disabled || transcribing || !_sttAvailable}
              onClick={holdToTalk ? undefined : onToggleVoice}
              onPointerDown={
                holdToTalk
                  ? (event) => {
                      if (event.button !== 0 && event.button != null) return;
                      event.preventDefault();
                      handleVoicePressStart();
                    }
                  : undefined
              }
              onPointerUp={holdToTalk ? handleVoicePressEnd : undefined}
              onPointerLeave={holdToTalk ? handleVoicePressEnd : undefined}
              onPointerCancel={holdToTalk ? handleVoicePressEnd : undefined}
              onContextMenu={
                holdToTalk ? (event) => event.preventDefault() : undefined
              }
              style={
                holdToTalk
                  ? { touchAction: "none", userSelect: "none" }
                  : undefined
              }
            >
              <Mic size={16} />
            </button>
          </Tooltip>

          {onVoiceStart &&
            onVoiceStop &&
            trigger(
              "voice",
              t("chat.composerVoice", "语音输入方式"),
              <ChevronDown size={14} />,
              <div className={styles.mobileOverflowMenu}>
                {(["click", "hold"] as const).map((mode) => {
                  const active = holdToTalk === (mode === "hold");
                  return (
                    <button
                      key={mode}
                      type="button"
                      aria-pressed={active}
                      className={styles.mobileOverflowItem}
                      onClick={() => {
                        setVoiceMode(mode);
                        closePlusMenu();
                      }}
                    >
                      <span>
                        {mode === "hold"
                          ? t("voice.holdToTalk", "按住说话")
                          : t(
                              "chat.composerVoiceClick",
                              "点击开始，再次点击结束",
                            )}
                      </span>
                      {active && <Check size={16} />}
                    </button>
                  );
                })}
              </div>,
            )}
        </div>
        {isStreaming ? (
          canSend ? (
            // Queue into the chip bar; ↵ Steer lives on the chip row.
            <Tooltip title={t("chat.queue.action")} mouseEnterDelay={0.4}>
              <button
                className={styles.sendBtn}
                onClick={onSubmit}
                title={t("chat.queue.action")}
                type="button"
                aria-label={t("chat.queue.action")}
              >
                <ListPlus size={18} />
              </button>
            </Tooltip>
          ) : (
            <Tooltip
              title={
                isTeam
                  ? t("chat.stopTeamHint", {
                      defaultValue:
                        "停止本轮生成；已开始的成员回复可能仍会继续推送",
                    })
                  : t("chat.stop", "Stop")
              }
              mouseEnterDelay={0.4}
            >
              <button
                className={styles.sendBtn}
                onClick={onCancel}
                title={
                  isTeam
                    ? t("chat.stopTeamHint", {
                        defaultValue:
                          "停止本轮生成；已开始的成员回复可能仍会继续推送",
                      })
                    : t("chat.stop", "Stop")
                }
                type="button"
                aria-label={t("chat.stop", "Stop")}
              >
                <Square size={18} />
              </button>
            </Tooltip>
          )
        ) : (
          <button
            className={styles.sendBtn}
            onClick={onSubmit}
            disabled={!canSend}
            aria-label={t("chat.send", "Send")}
            title={t("chat.send", "Send")}
            type="button"
          >
            <ArrowUp size={19} />
          </button>
        )}
      </div>
    </div>
  );
}
