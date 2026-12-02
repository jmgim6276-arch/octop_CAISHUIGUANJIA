/** Map workspace tree entry path to dashboard `/…` form for API calls. */
export function workspaceEntryPath(infoPath: string): string {
  if (infoPath.startsWith("/")) return infoPath;
  const normalized = infoPath.replace(/\\/g, "/").replace(/^\/+/, "");
  return normalized ? `/${normalized}` : "/";
}

/**
 * Normalize a tool-reported path into a workspace-relative fragment that the
 * workspace file API expects.
 *
 * Harness file tools may report an on-disk absolute path such as
 * ``/home/wally/.kxcz/agents/main/hello.py`` (or ``/workspace/hello.py`` on a
 * container where the workspace dir *is* ``/workspace``). The workspace viewer
 * always passes a relative path like ``/hello.py``; collapse absolute forms to
 * the same shape so the chat file box opens them instead of 404-ing.
 *
 * Returns the input unchanged when it is already relative or matches no known
 * layout, so non-workspace absolute paths fall through as before.
 */
export function toWorkspaceRelativePath(raw: string, agentId: string): string {
  if (!raw) return raw;
  let p = raw
    .trim()
    .replace(/\\/g, "/")
    .replace(/^file:\/\//i, "");

  const agentMarkers = [
    `/.kxcz/agents/${agentId.toLowerCase()}/`,
    `/.kxcz/workspaces/${agentId.toLowerCase()}/`,
    `/.kxcz/${agentId.toLowerCase()}/`,
    `/.octop/agents/${agentId.toLowerCase()}/`,
    `/.octop/workspaces/${agentId.toLowerCase()}/`,
  ];
  const lower = p.toLowerCase();
  const agentMarker = agentMarkers.find((marker) => lower.includes(marker));
  const idx = agentMarker ? lower.lastIndexOf(agentMarker) : -1;
  if (idx >= 0 && agentMarker) {
    p = p.slice(idx + agentMarker.length);
  } else if (p === "/workspace") {
    p = "";
  } else if (p.includes("/workspace/")) {
    p = p.slice(p.lastIndexOf("/workspace/") + "/workspace/".length);
  } else if (p.startsWith("/workspace")) {
    p = p.slice("/workspace".length);
  }

  const rel = p.replace(/^\/+/, "");
  return rel ? `/${rel}` : "/";
}
