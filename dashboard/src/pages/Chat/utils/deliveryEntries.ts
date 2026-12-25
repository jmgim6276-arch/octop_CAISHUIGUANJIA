export interface Entry {
  id: string;
  producer?: string;
  path: string;
  name: string;
  kind: "created" | "updated";
}

/** The stream, history and tool results all reference the same immutable file. */
export function deliveryEntries(raw: unknown): Entry[] {
  if (!Array.isArray(raw)) return [];
  return raw.filter(
    (entry): entry is Entry =>
      entry &&
      typeof entry.id === "string" &&
      /^[a-f0-9]{64}$/.test(entry.id) &&
      typeof entry.path === "string" &&
      !!entry.path.trim() &&
      typeof entry.name === "string" &&
      !!entry.name.trim() &&
      (entry.producer === undefined || typeof entry.producer === "string") &&
      (entry.kind === "created" || entry.kind === "updated"),
  );
}
