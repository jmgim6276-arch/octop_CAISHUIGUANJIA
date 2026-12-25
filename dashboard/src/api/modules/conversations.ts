import { request } from "../request";

export type TaskFilter = "pending" | "running" | "completed";
export type TaskStatus = TaskFilter | "interrupted" | "idle";
export type ConversationSource = "expert" | "team" | "cloud";
export type Conversation = {
  thread_id: string;
  agent_id: string;
  agent_name: string;
  title: string | null;
  last_active: number;
  customer_ids: string[];
  customer_names: string[];
  channel_type: string;
  pinned: boolean;
  status: TaskStatus;
  source: ConversationSource;
};
export type ConversationQuery = {
  status?: TaskFilter;
  agent?: string;
  customer?: string;
  q?: string;
  source?: ConversationSource;
  limit?: number;
  offset?: number;
};

export type TaskCounts = Record<"all" | TaskFilter, number>;
export type ConversationPage = {
  rows: Conversation[];
  total: number;
  counts: TaskCounts;
};

export const conversationsApi = {
  list: (query: ConversationQuery = {}, signal?: AbortSignal) => {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(query)) {
      if (value != null && value !== "") params.set(key, String(value));
    }
    return request<ConversationPage>(`/conversations?${params}`, { signal });
  },
};
