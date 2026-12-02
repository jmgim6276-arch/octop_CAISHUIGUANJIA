import type { TFunction } from "i18next";
import { parseApiError } from "../../utils/apiError";

/** Keep transport diagnostics out of the operator's recovery instructions. */
export function contentError(
  error: unknown,
  fallback: string,
  t: TFunction,
): string {
  const code = parseApiError(error)?.code;
  if (code) {
    const key = `apiErrors.${code}`;
    const translated = t(key);
    if (translated !== key) return translated;
  }
  return fallback;
}
