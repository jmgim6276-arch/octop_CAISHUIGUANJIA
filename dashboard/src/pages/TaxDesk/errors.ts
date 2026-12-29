import type { TFunction } from "i18next";
import { parseApiError } from "../../utils/apiError";

export function advisorError(
  error: unknown,
  t: TFunction,
  fallback: string,
): string {
  const message = parseApiError(error)?.message;
  switch (message) {
    case "already_open":
      return t("taxDesk.alreadyOpen");
    case "local_only":
      return t("taxDesk.nativeUnavailable");
    case "customer_mismatch":
      return t("taxDesk.customerMismatch");
    case "advisor_unavailable":
      return t("taxDesk.unavailable");
    case "busy":
      return t("taxDesk.busy");
    case "file_too_large":
    case "empty_file":
    case "unsupported_file":
      return t("taxDesk.invalidFile");
    default:
      // Native field validation is returned as Chinese text. Avoid exposing internal error codes.
      return message && /[\u3400-\u9fff]/.test(message)
        ? message
        : t("taxDesk." + fallback);
  }
}
