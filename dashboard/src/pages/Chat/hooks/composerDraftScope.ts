/** Shared by the live editor and task entry points that inspect its saved draft. */
export function composerDraftScope(
  ownerId: number | undefined,
  agentId: string | null | undefined,
  customerId?: string | null,
) {
  if (!agentId) return agentId;
  if (customerId) return JSON.stringify([ownerId, agentId, customerId]);
  return ownerId != null ? JSON.stringify([ownerId, agentId]) : agentId;
}
