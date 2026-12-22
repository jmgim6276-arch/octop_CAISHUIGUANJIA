import { useCallback, useEffect, useMemo, useState } from "react";
import {
  conversationsApi,
  type ConversationPage,
  type ConversationQuery,
} from "../../api/modules/conversations";
import type { Conversation } from "../../api/modules/conversations";
import { octopThreadsApi } from "../../api/modules/octopThreads";
import { useAgent } from "../../context/AgentContext";
import { isRemoteShadowAgent } from "../../utils/remoteExpert";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import { onStreamEvent } from "../Chat/hooks/chatStore";

const emptyPage: ConversationPage = {
  rows: [],
  counts: { all: 0, pending: 0, running: 0, completed: 0 },
  total: 0,
};

type CloudExpert = {
  agent_id: string;
  name: string;
  bridge_disconnected?: boolean;
};
const compareRows = (a: Conversation, b: Conversation) =>
  Number(b.pinned) - Number(a.pinned) || b.last_active - a.last_active;

// Older peers return activity flags only. A quiet conversation is not evidence
// that its last task completed; keep it under All until a result is known.
async function cloudConversations(experts: CloudExpert[]) {
  const settled = await Promise.allSettled(
    experts.map(async (expert) => {
      if (expert.bridge_disconnected) throw new Error("Offline");
      const threads = await octopThreadsApi.list(expert.agent_id, 500);
      return threads
        .filter(
          (row) =>
            row.has_messages ||
            row.title ||
            row.last_active ||
            row.turn_active ||
            row.awaiting_user,
        )
        .map(
          (row): Conversation => ({
            thread_id: row.thread_id,
            agent_id: expert.agent_id,
            agent_name: expert.name,
            source: "cloud",
            title: row.title,
            pinned: !!row.pinned,
            customer_ids: [],
            customer_names: [],
            last_active: row.last_active || row.created_at,
            channel_type: row.channel_type,
            status: row.awaiting_user
              ? "pending"
              : row.turn_active
              ? "running"
              : row.pending_plan_path
              ? "pending"
              : "idle",
          }),
        );
    }),
  );
  return {
    rows: settled.flatMap((item) =>
      item.status === "fulfilled" ? item.value : [],
    ),
    failed: settled.some((item) => item.status === "rejected"),
  };
}

async function localPage(query: ConversationQuery, signal: AbortSignal) {
  if (query.source === "cloud") return emptyPage;
  const limit = query.limit || 20;
  let page = await conversationsApi.list(
    { ...query, limit: Math.min(limit, 200) },
    signal,
  );
  const offset = query.offset || 0;
  while (
    page.rows.length < Math.min(page.total - offset, limit) &&
    !signal.aborted
  ) {
    const next = await conversationsApi.list(
      {
        ...query,
        offset: offset + page.rows.length,
        limit: Math.min(limit - page.rows.length, 200),
      },
      signal,
    );
    if (!next.rows.length) break;
    page = { ...next, rows: page.rows.concat(next.rows) };
  }
  return page;
}

interface Snapshot extends ConversationPage {
  key: string;
  loading: boolean;
  error: boolean;
}

/** A changed filter or signed-in identity must never display the last user's results. */
export function useConversations(
  query: ConversationQuery = {},
  enabled = true,
) {
  const id = useCurrentUser()?.id;
  const { agents } = useAgent();
  const { agent, customer, q, source, status, limit = 20, offset = 0 } = query;
  const remoteKey = useMemo(
    () =>
      JSON.stringify(
        agents
          .filter(
            (a) => isRemoteShadowAgent(a) && (!agent || a.agent_id === agent),
          )
          .map(({ agent_id, name, bridge_disconnected }) => ({
            agent_id,
            name,
            bridge_disconnected,
          })),
      ),
    [agents, agent],
  );
  const includeCloud =
    (!source || source === "cloud") && !customer && remoteKey !== "[]";
  const key = JSON.stringify([
    id,
    agent,
    customer,
    q,
    source,
    status,
    limit,
    offset,
    includeCloud,
  ]);
  const cloudKey = JSON.stringify([id, remoteKey]);
  const [cloud, setCloud] = useState<{
    key: string;
    rows: Conversation[];
    failed: boolean;
  }>();
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [version, setVersion] = useState(0);
  const refresh = useCallback(() => setVersion((value) => value + 1), []);

  useEffect(() => {
    if (!enabled) return;
    const filters = {
      agent,
      customer,
      q,
      source,
      status,
      limit: includeCloud ? limit + offset : limit,
      offset: includeCloud ? 0 : offset,
    };
    let active: AbortController | undefined;
    let timer: number | undefined;
    function load() {
      if (active) return;
      const controller = new AbortController();
      active = controller;
      void localPage(filters, controller.signal)
        .then((page) => {
          if (!controller.signal.aborted)
            setSnapshot({ ...page, key, loading: false, error: false });
        })
        .catch(() => {
          if (!controller.signal.aborted)
            setSnapshot((previous) => ({
              ...(previous?.key === key ? previous : emptyPage),
              key,
              loading: false,
              error: true,
            }));
        })
        .finally(() => {
          active = undefined;
        });
    }
    function visible() {
      if (!document.hidden) load();
    }
    const off = onStreamEvent(() => {
      window.clearTimeout(timer);
      timer = window.setTimeout(visible, 300);
    });
    load();
    const interval = window.setInterval(visible, 15000);
    document.addEventListener("visibilitychange", visible);
    window.addEventListener("focus", visible);
    return () => {
      off();
      active?.abort();
      window.clearTimeout(timer);
      window.clearInterval(interval);
      window.removeEventListener("focus", visible);
      document.removeEventListener("visibilitychange", visible);
    };
  }, [
    key,
    enabled,
    version,
    agent,
    customer,
    q,
    source,
    status,
    limit,
    offset,
    includeCloud,
  ]);

  // Never hold up the local history while a bridge is unavailable.
  useEffect(() => {
    if (!enabled || !includeCloud) return;
    let disposed = false;
    let busy = false;
    function fetchCloud() {
      if (busy || document.hidden) return;
      busy = true;
      void cloudConversations(JSON.parse(remoteKey))
        .then((result) => {
          if (!disposed) setCloud({ ...result, key: cloudKey });
        })
        .finally(() => {
          busy = false;
        });
    }
    fetchCloud();
    const interval = window.setInterval(fetchCloud, 60000);
    window.addEventListener("focus", fetchCloud);
    return () => {
      disposed = true;
      window.clearInterval(interval);
      window.removeEventListener("focus", fetchCloud);
    };
  }, [enabled, includeCloud, remoteKey, cloudKey, version]);

  const visible =
    enabled && snapshot?.key === key
      ? snapshot
      : { ...emptyPage, loading: enabled, error: false };
  if (!enabled || !includeCloud)
    return { ...visible, refresh, cloudFailed: false };
  const cloudReady = cloud?.key === cloudKey;
  const counts = { ...visible.counts };
  const matching = (cloudReady ? cloud.rows : []).filter((row) => {
    if (
      q &&
      ![row.title, row.agent_name].some(
        (name) => name?.toLowerCase().includes(q.toLowerCase().trim()),
      )
    )
      return false;
    counts.all++;
    if (row.status === "pending" || row.status === "running")
      counts[row.status]++;
    return !status || row.status === status;
  });
  const rows = visible.rows
    .concat(matching)
    .sort(compareRows)
    .slice(offset, offset + limit);
  return {
    ...visible,
    rows,
    counts,
    total: counts[status || "all"],
    refresh,
    cloudFailed: !!(cloudReady && cloud.failed),
    loading: visible.loading || (!cloudReady && source === "cloud"),
  };
}
