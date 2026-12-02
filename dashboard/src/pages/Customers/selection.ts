/** Explicit per-conversation context; never inferred from the archive worker. */
const selections = new Map<string, string | null>();
const storageKey = "kxcz:customer-context";
try {
  for (const [key, value] of Object.entries(
    JSON.parse(sessionStorage.getItem(storageKey) || "{}"),
  ))
    if (typeof value === "string" || value === null) selections.set(key, value);
} catch {
  /* Private browser storage may be unavailable. */
}
let lastChatModel = "";
export function rememberChatModel(ref: string | null | undefined) {
  lastChatModel = ref || "";
}
export function currentChatModel() {
  return lastChatModel;
}
export function selectCustomer(
  agent: string,
  session: string,
  customer: string | null,
) {
  selections.set(`${agent}:${session}`, customer);
  try {
    sessionStorage.setItem(
      storageKey,
      JSON.stringify(Object.fromEntries(selections)),
    );
  } catch {
    /* Keep the in-memory choice. */
  }
}
export function selectedCustomer(agent: string, session: string) {
  return selections.get(`${agent}:${session}`) ?? null;
}
export function clearCustomerSelections() {
  selections.clear();
  lastChatModel = "";
  try {
    sessionStorage.removeItem(storageKey);
  } catch {
    /* Storage may be disabled. */
  }
}
