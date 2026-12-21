/**
 * useChatComposerResources.test.tsx — per-expert knowledge base selection.
 *
 * Regression for the "remember KB selection" bug: one global selection array
 * + a touched flag reset on expert switch meant Expert B's selection leaked
 * into (or replaced) Expert A's remembered selection when switching back.
 * Selection is now persisted per expert (chatStorage) and restored on switch.
 */

import { renderHook, waitFor, act } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../../api/modules/connectors", () => ({
  connectorsApi: {
    listInstances: vi.fn().mockResolvedValue([
      {
        status: "active",
        has_credentials: true,
        mcp_server_name: "c1",
        display_name: "C1",
        owner_user_id: 7,
        kind: "mcp",
      },
      {
        status: "active",
        has_credentials: true,
        mcp_server_name: "c2",
        display_name: "C2",
        owner_user_id: 7,
        kind: "mcp",
      },
    ]),
  },
}));
vi.mock("../../../api/modules/provider", () => ({
  providerApi: {
    listResolvedModels: vi.fn().mockResolvedValue([]),
    getActiveModel: vi.fn().mockResolvedValue(null),
  },
}));
vi.mock("../../../api/modules/preferences", () => ({
  preferencesApi: {
    get: vi.fn().mockResolvedValue(null),
    set: vi.fn().mockResolvedValue(undefined),
  },
}));
vi.mock("../../../api/modules/octopThreads", () => ({
  octopThreadsApi: {
    patch: vi.fn().mockResolvedValue({}),
    rebind: vi.fn().mockResolvedValue({}),
  },
}));
vi.mock("react-router-dom", () => ({ useNavigate: () => vi.fn() }));
vi.mock("../../../api/request", () => ({
  request: vi.fn().mockResolvedValue(null),
}));
vi.mock("../../../api/modules/knowledgeBases", () => ({
  knowledgeBasesApi: {
    getCapability: vi.fn().mockResolvedValue({ usable: true }),
    list: vi.fn().mockResolvedValue([
      { id: "k1", default_open: false, owner_user_id: 7 },
      { id: "k2", default_open: false, owner_user_id: 7 },
      { id: "k3", default_open: false, owner_user_id: 7 },
      { id: "k4", default_open: false, owner_user_id: 7 },
    ]),
  },
}));
vi.mock("../../../hooks/useCurrentUser", () => ({
  useCurrentUser: () => ({ id: 7 }),
}));
const { agentState } = vi.hoisted(() => ({
  agentState: {
    agents: [
      { agent_id: "expertA", knowledge_base_ids: ["k1"] },
      { agent_id: "expertB", knowledge_base_ids: ["k3"] },
    ] as Array<Record<string, unknown>>,
  },
}));

vi.mock("../../../context/AgentContext", () => ({
  useAgent: () => ({ agents: agentState.agents }),
}));

import { preferencesApi } from "../../../api/modules/preferences";
import { octopThreadsApi } from "../../../api/modules/octopThreads";
import { useChatComposerResources } from "./useChatComposerResources";
import { useChatSessionActions } from "./useChatSessionActions";

const baseAgents = [
  { agent_id: "expertA", knowledge_base_ids: ["k1"] },
  { agent_id: "expertB", knowledge_base_ids: ["k3"] },
];

beforeEach(() => {
  localStorage.clear();
  agentState.agents = baseAgents.map((item) => ({ ...item }));
  vi.mocked(preferencesApi.get).mockResolvedValue(null as never);
});

describe("useChatComposerResources — per-expert KB selection", () => {
  it("isolates selected connections and knowledge bases for customers in the same conversation", async () => {
    const { result, rerender } = renderHook(
      (customer: string) =>
        useChatComposerResources(
          "expertA",
          "existing",
          undefined,
          undefined,
          undefined,
          undefined,
          undefined,
          undefined,
          customer,
        ),
      { initialProps: "first" },
    );
    await waitFor(() =>
      expect(result.current.selectedKnowledgeBaseIds).toEqual(["k1"]),
    );
    act(() => {
      result.current.handleKnowledgeBaseIdsChange(["k2"]);
      result.current.handleConnectorsChange(["c1"]);
    });
    rerender("second");
    await waitFor(() =>
      expect(result.current.selectedKnowledgeBaseIds).toEqual(["k1"]),
    );
    expect(result.current.selectedConnectors).toEqual([]);
    rerender("first");
    await waitFor(() =>
      expect(result.current.selectedKnowledgeBaseIds).toEqual(["k2"]),
    );
    expect(result.current.selectedConnectors).toEqual(["c1"]);
  });

  it("restores expert A's manual selection after switching A -> B -> A", async () => {
    const threadId = "thread-existing"; // existing session → saved prefs apply
    const { result, rerender } = renderHook(
      ({ agentId }: { agentId: string }) =>
        useChatComposerResources(agentId, threadId),
      { initialProps: { agentId: "expertA" } },
    );

    // A starts with its expert default (k1)
    await waitFor(() =>
      expect(result.current.selectedKnowledgeBaseIds).toEqual(["k1"]),
    );

    // user manually adds k2 in expert A
    act(() => result.current.handleKnowledgeBaseIdsChange(["k1", "k2"]));
    expect(result.current.selectedKnowledgeBaseIds).toEqual(["k1", "k2"]);

    // switch to expert B: B's own default, nothing leaked from A
    rerender({ agentId: "expertB" });
    await waitFor(() =>
      expect(result.current.selectedKnowledgeBaseIds).toEqual(["k3"]),
    );

    // user selects k3+k4 in expert B
    act(() => result.current.handleKnowledgeBaseIdsChange(["k3", "k4"]));

    // switch back to expert A: remembered k1+k2 (was: k3/k4 leak or reset)
    rerender({ agentId: "expertA" });
    await waitFor(() =>
      expect(result.current.selectedKnowledgeBaseIds).toEqual(["k1", "k2"]),
    );

    // and back to B: remembered k3+k4
    rerender({ agentId: "expertB" });
    await waitFor(() =>
      expect(result.current.selectedKnowledgeBaseIds).toEqual(["k3", "k4"]),
    );
  });

  it("does not leak a cleared selection across experts", async () => {
    const threadId = "thread-existing";
    const { result, rerender } = renderHook(
      ({ agentId }: { agentId: string }) =>
        useChatComposerResources(agentId, threadId),
      { initialProps: { agentId: "expertA" } },
    );
    await waitFor(() =>
      expect(result.current.selectedKnowledgeBaseIds).toEqual(["k1"]),
    );

    // user clears A's selection entirely (explicit empty is a choice)
    act(() => result.current.handleKnowledgeBaseIdsChange([]));

    rerender({ agentId: "expertB" });
    await waitFor(() =>
      expect(result.current.selectedKnowledgeBaseIds).toEqual(["k3"]),
    );
    act(() => result.current.handleKnowledgeBaseIdsChange(["k4"]));

    rerender({ agentId: "expertA" });
    await waitFor(() =>
      expect(result.current.selectedKnowledgeBaseIds).toEqual([]),
    );
  });

  it("connectors get the same per-expert isolation (aligned with KB fix)", async () => {
    const threadId = "thread-existing";
    const { result, rerender } = renderHook(
      ({ agentId }: { agentId: string }) =>
        useChatComposerResources(agentId, threadId),
      { initialProps: { agentId: "expertA" } },
    );
    await waitFor(() => expect(result.current.chatConnectors.length).toBe(2));

    // manual connector selection in A (saved per agent)
    act(() => result.current.handleConnectorsChange(["c1"]));
    expect(result.current.selectedConnectors).toEqual(["c1"]);

    // switch to B: A's c1 must NOT leak; B has no saved prefs / defaults
    rerender({ agentId: "expertB" });
    await waitFor(() => expect(result.current.selectedConnectors).toEqual([]));

    // manual selection in B, then back to A: each expert remembers its own
    act(() => result.current.handleConnectorsChange(["c2"]));
    rerender({ agentId: "expertA" });
    await waitFor(() =>
      expect(result.current.selectedConnectors).toEqual(["c1"]),
    );
    rerender({ agentId: "expertB" });
    await waitFor(() =>
      expect(result.current.selectedConnectors).toEqual(["c2"]),
    );
  });
});

describe("useChatComposerResources — expert default model", () => {
  it("prefers the expert default over the account preferred model", async () => {
    agentState.agents = [
      {
        agent_id: "expertA",
        default_model: "prov/expert",
        knowledge_base_ids: ["k1"],
      },
    ];
    vi.mocked(preferencesApi.get).mockResolvedValue({
      locale: "zh",
      remote_browser_bookmarks: [],
      preferred_model: "prov/preferred",
      model_reasoning: {},
    });

    const { result } = renderHook(() =>
      useChatComposerResources("expertA", null),
    );

    await waitFor(() =>
      expect(result.current.selectedModel).toBe("prov/expert"),
    );
  });

  it("uses the account preferred model when the expert default is Auto", async () => {
    vi.mocked(preferencesApi.get).mockResolvedValue({
      locale: "zh",
      remote_browser_bookmarks: [],
      preferred_model: "prov/preferred",
      model_reasoning: {},
    });

    const { result } = renderHook(() =>
      useChatComposerResources("expertA", null),
    );

    await waitFor(() =>
      expect(result.current.selectedModel).toBe("prov/preferred"),
    );
  });

  it("keeps an explicit thread model ahead of the expert default", async () => {
    agentState.agents = [
      {
        agent_id: "expertA",
        default_model: "prov/expert",
        knowledge_base_ids: ["k1"],
      },
    ];

    const { result } = renderHook(() =>
      useChatComposerResources("expertA", "thread-existing", "prov/sticky"),
    );

    await waitFor(() =>
      expect(result.current.selectedModel).toBe("prov/sticky"),
    );
  });
});

describe("useChatComposerResources — peer expert defaults", () => {
  it("shows the peer expert's model, connectors, knowledge bases, and mode", async () => {
    agentState.agents = [
      {
        agent_id: "bridge:cid:peer",
        bridge: true,
        bridge_connection_id: "cid",
        default_model: "prov/peer",
        knowledge_base_ids: ["k2"],
        mcp_servers: ["c2"],
        config: { conversation_mode: "plan" },
      },
    ];
    vi.mocked(preferencesApi.get).mockResolvedValue({
      locale: "zh",
      remote_browser_bookmarks: [],
      preferred_model: "prov/local",
      model_reasoning: {},
    });

    const { result } = renderHook(() =>
      useChatComposerResources("bridge:cid:peer", null),
    );

    await waitFor(() => {
      expect(result.current.selectedModel).toBe("prov/peer");
      expect(result.current.selectedConnectors).toEqual(["c2"]);
      expect(result.current.selectedKnowledgeBaseIds).toEqual(["k2"]);
      expect(result.current.conversationMode).toBe("plan");
    });
  });
});

describe("conversation model settings survive navigation", () => {
  it.each(["new", "expert", "switch"])(
    "%s chat navigation does not reset the previous thread to auto",
    async (action) => {
      const { result, rerender } = renderHook(
        ({ thread }: { thread: string | null }) => {
          const resources = useChatComposerResources(
            "expertA",
            thread,
            "prov/glm-5.2",
            "disabled",
          );
          const actions = useChatSessionActions({
            resolvedAgentId: "expertA",
            activeThreadId: thread,
            sessions: [],
            isMobile: false,
            setActiveAgent: vi.fn(),
            setSidebarOpen: vi.fn(),
            setSelectedModel: resources.setSelectedModel,
            setHasBrowserTool: vi.fn(),
            deleteSession: vi.fn().mockResolvedValue(true),
            clearMessages: vi.fn(),
            resetNavForAgentSwitch: vi.fn(),
            markInitialNavDone: vi.fn(),
          });
          return { resources, actions };
        },
        { initialProps: { thread: "previous-thread" as string | null } },
      );
      await waitFor(() =>
        expect(result.current.resources.reasoningMode).toBe("disabled"),
      );
      vi.mocked(octopThreadsApi.patch).mockClear();
      act(() => {
        if (action === "new") result.current.actions.handleNewChat();
        if (action === "expert")
          result.current.actions.handleNewChatWithAgent("expertB");
        if (action === "switch")
          result.current.actions.handleSelectSession("another-thread");
      });
      expect(octopThreadsApi.patch).not.toHaveBeenCalled();
      rerender({ thread: null });
      rerender({ thread: "previous-thread" });
      await waitFor(() => {
        expect(result.current.resources.selectedModel).toBe("prov/glm-5.2");
        expect(result.current.resources.reasoningMode).toBe("disabled");
      });
      act(() =>
        result.current.resources.handleReasoningChange("enabled", "low"),
      );
      expect(octopThreadsApi.patch).toHaveBeenLastCalledWith(
        "expertA",
        "previous-thread",
        {
          reasoning_mode: "enabled",
          reasoning_effort: "low",
        },
      );
    },
  );
});

describe("new task draft knowledge scope", () => {
  it("keeps an upload-only task free of other defaults after first send", async () => {
    const { result, rerender } = renderHook(
      ({ threadId }: { threadId: string | null }) =>
        useChatComposerResources(
          "expertA",
          threadId,
          null,
          null,
          null,
          null,
          null,
          { agentId: "expertA", userId: 7, id: null },
        ),
      { initialProps: { threadId: null as string | null } },
    );
    await waitFor(() =>
      expect(result.current.chatKnowledgeBases).toHaveLength(4),
    );
    rerender({ threadId: "real-thread" });
    await waitFor(() =>
      expect(result.current.chatKnowledgeBases).toHaveLength(4),
    );
    expect(result.current.selectedKnowledgeBaseIds).toEqual([]);
  });
  it.each([
    ["k2", "expertA", 7, ["k2"]],
    ["unknown", "expertA", 7, []],
    [null, "expertA", 7, []],
    ["k2", "expertB", 7, ["k1"]],
    ["k2", "expertA", 88, ["k1"]],
  ] as const)(
    "restricts the task reference %s to expert %s, user %s",
    async (id, agentId, userId, expected) => {
      const { result } = renderHook(() =>
        useChatComposerResources(
          "expertA",
          null,
          null,
          null,
          null,
          null,
          null,
          { id, agentId, userId },
        ),
      );
      await waitFor(() =>
        expect(result.current.chatKnowledgeBases).toHaveLength(4),
      );
      expect(result.current.selectedKnowledgeBaseIds).toEqual(expected);
    },
  );
  it("lets the user remove a task reference and clears it on expert switch", async () => {
    const { result, rerender } = renderHook(
      ({ agentId }) =>
        useChatComposerResources(agentId, null, null, null, null, null, null, {
          agentId: "expertA",
          userId: 7,
          id: "k2",
        }),
      { initialProps: { agentId: "expertA" } },
    );
    await waitFor(() =>
      expect(result.current.selectedKnowledgeBaseIds).toEqual(["k2"]),
    );
    act(() => result.current.handleKnowledgeBaseIdsChange([]));
    expect(result.current.selectedKnowledgeBaseIds).toEqual([]);
    rerender({ agentId: "expertB" });
    await waitFor(() =>
      expect(result.current.selectedKnowledgeBaseIds).toEqual(["k3"]),
    );
    rerender({ agentId: "expertA" });
    await waitFor(() =>
      expect(result.current.selectedKnowledgeBaseIds).toEqual(["k1"]),
    );
  });
});
