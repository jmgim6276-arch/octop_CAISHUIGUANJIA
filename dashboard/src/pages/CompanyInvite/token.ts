/** Invitation secrets stay in URL fragments / request bodies, never query strings. */
export function invitationToken(input: string): string | null {
  const trimmed = input.trim();
  let token = trimmed;
  if (trimmed.includes("://")) {
    try {
      const url = new URL(trimmed);
      if (url.protocol !== "https:" || url.pathname !== "/company-invite")
        return null;
      token = new URLSearchParams(url.hash.slice(1)).get("token") || "";
    } catch {
      return null;
    }
  }
  return /^[A-Za-z0-9_-]{32,128}$/.test(token) ? token : null;
}
