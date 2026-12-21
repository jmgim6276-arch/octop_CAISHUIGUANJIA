import { useState, type CSSProperties } from "react";
import { Alert, Button, Empty, Modal, Spin } from "antd";
import {
  ArrowLeft,
  ChartColumn,
  ChevronRight,
  FileCheck,
  FileSpreadsheet,
  Info,
  Library,
  Settings2,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import { useLocation, useNavigate } from "react-router-dom";
import {
  agentToolsApi,
  type ToolSettingsItem,
} from "../../../api/modules/agentTools";
import {
  knowledgeBasesApi,
  type KnowledgeBase,
} from "../../../api/modules/knowledgeBases";
import { useAgent } from "../../../context/AgentContext";
import { useAsyncResource } from "../../../hooks/useAsyncResource";
import { useCurrentUser } from "../../../hooks/useCurrentUser";
import { isAgentChatReady } from "../../../utils/agentError";
import { isOwnedExpert } from "../../../utils/sharedExpert";
import { userCan } from "../../../utils/permissions";
import { readInputDraft } from "../../Chat/hooks/chatStore";
import { composerDraftScope } from "../../Chat/hooks/composerDraftScope";
import { selectedCustomer } from "../../Customers/selection";
import { useSkills } from "../Skills/useSkills";
import ToolsTabs from "./ToolsTabs";
import styles from "./TaskTools.module.less";

const tasks = [
  {
    key: "invoice",
    icon: FileSpreadsheet,
    accent: "#15866b",
    skill: "ocr-and-documents",
    tools: ["read_file"],
  },
  {
    key: "contract",
    icon: FileCheck,
    accent: "#476db3",
    skill: "ocr-and-documents",
    tools: ["read_file"],
  },
  {
    key: "policy",
    icon: Library,
    accent: "#8261be",
    skill: null,
    tools: ["search_knowledge"],
  },
  {
    key: "report",
    icon: ChartColumn,
    accent: "#b76e31",
    skill: "plan",
    tools: ["read_file", "write_todos"],
  },
] as const;
type Task = (typeof tasks)[number];
type Draft = { text: string; id: string | null };
type Dialog =
  | {
      kind: "blocked";
      task: Task;
      reason: string;
      skill: boolean;
      search: string;
    }
  | { kind: "library"; bases: KnowledgeBase[]; failed?: boolean }
  | { kind: "append"; draft: Draft; original: string };

export default function TaskTools({ agentId }: { agentId: string | null }) {
  const { t } = useTranslation();
  const { state } = useLocation();
  const [settings, setSettings] = useState<string | null>(
    typeof state?.taskToolSearch === "string" ? state.taskToolSearch : null,
  );
  if (!agentId) return <Empty description={t("skills.noAgentSelected")} />;
  if (settings !== null)
    return (
      <>
        <Button
          className={styles.back}
          type="text"
          icon={<ArrowLeft size={16} />}
          onClick={() => setSettings(null)}
        >
          {t("toolSettings.tasks.back")}
        </Button>
        <ToolsTabs agentId={agentId} initialSearch={settings} />
      </>
    );
  return <ConfiguredTasks agentId={agentId} settings={setSettings} />;
}

type TaskProps = { agentId: string; settings: (query: string) => void };

function ConfiguredTasks(props: TaskProps) {
  const { skills, loading } = useSkills(props.agentId);
  return <CommonTasks {...props} skills={skills} loadingSkills={loading} />;
}

// Workbench and settings use the same checks and prompts, but only the
// workbench can safely read an in-progress, customer-specific editor draft.
export function CommonTasks({
  agentId,
  settings,
  skills,
  loadingSkills,
  composer,
}: TaskProps & {
  skills: ReturnType<typeof useSkills>["skills"];
  loadingSkills: boolean;
  composer?: {
    draft: () => string;
    apply: (text: string, knowledgeBaseId: string | null) => void;
  };
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const user = useCurrentUser();
  const { agents } = useAgent();
  const expert = agents.find((item) => item.agent_id === agentId);
  const ready =
    !!user &&
    !!expert &&
    isOwnedExpert(expert) &&
    isAgentChatReady(expert.state, expert);

  const {
    data: tools,
    loading,
    refresh,
  } = useAsyncResource<ToolSettingsItem[] | null>(
    null,
    async () =>
      (await agentToolsApi.get(agentId)).tools.filter(
        (tool) => tool.source === "builtin",
      ),
    [agentId],
  );
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [checking, setChecking] = useState(false);
  const off = tools?.filter((tool) => !tool.enabled).length ?? 0;

  function openDraft(draft: Draft, confirmed?: string) {
    if (!ready || !user) return;
    const original = composer
      ? composer.draft()
      : readInputDraft(
          composerDraftScope(
            user.id,
            agentId,
            selectedCustomer(agentId, "__empty__"),
          ),
          null,
        );
    if (original && original !== draft.text && original !== confirmed) {
      setDialog({ kind: "append", draft, original });
      return;
    }
    const prefillInput =
      original && original !== draft.text
        ? original + "\n\n" + draft.text
        : draft.text;
    setDialog(null);
    if (composer) {
      composer.apply(prefillInput, draft.id);
      return;
    }
    navigate("/chat/" + encodeURIComponent(agentId), {
      state: {
        prefillInput,
        taskKnowledge: { agentId, userId: user.id, id: draft.id },
      },
    });
  }

  function policyDraft(id: string | null) {
    openDraft({
      text: t(
        id
          ? "toolSettings.tasks.policy.prompt"
          : "toolSettings.tasks.policy.uploadPrompt",
      ),
      id,
    });
  }

  async function chooseLibrary() {
    if (checking) return;
    setDialog(null);
    setChecking(true);
    try {
      const capability = await knowledgeBasesApi.getCapability(agentId);
      const bases = capability.usable
        ? await knowledgeBasesApi.list(agentId)
        : [];
      setDialog({ kind: "library", bases });
    } catch {
      setDialog({ kind: "library", bases: [], failed: true });
    } finally {
      setChecking(false);
    }
  }

  function blocker(task: Task): Extract<Dialog, { kind: "blocked" }> | null {
    const skill =
      task.skill &&
      skills.find(
        (item) =>
          item.kind === "builtin" && item.slug === task.skill && !item.enabled,
      );
    if (skill)
      return {
        kind: "blocked",
        task,
        skill: true,
        search: skill.slug,
        reason: t("toolSettings.tasks.blocked", {
          name: skill.displayName || skill.name,
        }),
      };
    for (const name of task.tools) {
      const tool = tools?.find((item) => item.name === name);
      if (!tool?.enabled || tool.available === false) {
        return {
          kind: "blocked",
          task,
          skill: false,
          search: name,
          reason: t(
            !tool || tool.available === false
              ? "toolSettings.tasks.unavailable"
              : "toolSettings.tasks.blocked",
            { name: tool?.label || name },
          ),
        };
      }
    }
    return null;
  }

  return (
    <div className={composer ? styles.workbench : styles.tasks}>
      {!composer && (
        <>
          <div className={styles.header}>
            <h3>{t("toolSettings.tasks.title")}</h3>
            {expert && isOwnedExpert(expert) && (
              <Button
                icon={<Settings2 size={16} />}
                onClick={() => settings("")}
              >
                {t("toolSettings.title")}
              </Button>
            )}
          </div>
          <p>
            {t(
              ready
                ? "toolSettings.tasks.intro"
                : "toolSettings.tasks.inactive",
            )}
          </p>
        </>
      )}{" "}
      {loading || loadingSkills ? (
        <Spin />
      ) : !tools ? (
        <Alert
          type="warning"
          showIcon
          message={t("toolSettings.loadFailed")}
          action={
            <Button onClick={() => void refresh()}>
              {t("toolSettings.tasks.reload")}
            </Button>
          }
        />
      ) : (
        <>
          <div
            className={styles.grid}
            role="group"
            aria-label={t("toolSettings.tasks.title")}
          >
            {tasks.map((task) => {
              const blocked = blocker(task);
              const Icon = task.icon;
              return (
                <button
                  type="button"
                  key={task.key}
                  disabled={!ready || checking}
                  className={styles.task}
                  title={
                    composer
                      ? blocked?.reason ??
                        t("toolSettings.tasks." + task.key + ".description")
                      : undefined
                  }
                  onClick={() => {
                    if (blocked) setDialog(blocked);
                    else if (task.key === "policy") void chooseLibrary();
                    else
                      openDraft({
                        text: t("toolSettings.tasks." + task.key + ".prompt"),
                        id: null,
                      });
                  }}
                >
                  <span
                    className={styles.icon}
                    style={{ "--accent": task.accent } as CSSProperties}
                  >
                    <Icon size={composer ? 17 : 21} />
                  </span>
                  <span className={styles.copy}>
                    <strong>
                      {t("toolSettings.tasks." + task.key + ".title")}
                    </strong>
                    {!composer && (
                      <span>
                        {blocked?.reason ??
                          t("toolSettings.tasks." + task.key + ".description")}
                      </span>
                    )}
                  </span>
                  {checking && task.key === "policy" ? (
                    <Spin size="small" />
                  ) : (
                    !composer && <ChevronRight aria-hidden size={16} />
                  )}
                </button>
              );
            })}
          </div>
          {!composer && off > 0 && (
            <p>{t("toolSettings.tasks.off", { count: off })}</p>
          )}
        </>
      )}
      {!composer && (
        <p className={styles.note}>
          <Info size={15} />
          {t("toolSettings.tasks.hint")}
        </p>
      )}
      <Modal
        open={!!dialog}
        onCancel={() => setDialog(null)}
        footer={null}
        title={
          dialog?.kind === "append"
            ? t("toolSettings.tasks.appendTitle")
            : dialog?.kind === "library"
            ? t("toolSettings.tasks.selectBase")
            : dialog?.reason
        }
      >
        {dialog?.kind === "append" && (
          <>
            <p>{t("toolSettings.tasks.appendHint")}</p>
            <Button
              type="primary"
              disabled={!ready}
              onClick={() => openDraft(dialog.draft, dialog.original)}
            >
              {t("toolSettings.tasks.append")}
            </Button>
          </>
        )}
        {dialog?.kind === "blocked" && (
          <>
            <p>{t("toolSettings.tasks.blockedHint")}</p>
            <div className={styles.actions}>
              {dialog.skill ? (
                userCan(user, "skills") && (
                  <Button
                    onClick={() =>
                      navigate("/personalization/skills", {
                        state: { showBuiltinSkills: true },
                      })
                    }
                  >
                    {t("toolSettings.tasks.viewSkills")}
                  </Button>
                )
              ) : (
                <Button onClick={() => settings(dialog.search)}>
                  {t("toolSettings.tasks.viewSettings")}
                </Button>
              )}
              {dialog.task.key === "policy" && (
                <Button onClick={() => policyDraft(null)}>
                  {t("toolSettings.tasks.upload")}
                </Button>
              )}
            </div>
          </>
        )}
        {dialog?.kind === "library" && (
          <>
            <p>
              {t(
                dialog.failed
                  ? "toolSettings.tasks.failed"
                  : dialog.bases.length
                  ? "toolSettings.tasks.selectHint"
                  : "toolSettings.tasks.empty",
              )}
            </p>
            <div className={styles.bases}>
              {dialog.bases.map((base) => (
                <button
                  key={base.id}
                  type="button"
                  className={styles.task}
                  onClick={() => policyDraft(base.id)}
                >
                  <Library size={18} />
                  <span className={styles.copy}>
                    <strong>{base.name}</strong>
                    <span>
                      {[
                        base.owner_display_name || base.owner_username,
                        t("toolSettings.tasks.documents", {
                          count: base.doc_count,
                        }),
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </span>
                  </span>
                  <ChevronRight size={16} />
                </button>
              ))}
            </div>
            <div className={styles.actions}>
              {dialog.failed && (
                <Button onClick={() => void chooseLibrary()}>
                  {t("toolSettings.tasks.reload")}
                </Button>
              )}
              <Button onClick={() => policyDraft(null)}>
                {t("toolSettings.tasks.upload")}
              </Button>
            </div>
          </>
        )}
      </Modal>
    </div>
  );
}
