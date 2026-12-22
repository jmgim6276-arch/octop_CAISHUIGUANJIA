import type { CatalogModel } from "../../api/modules/companyModels";

export const catalogLimit = 30;

// These names become customer-facing catalog data regardless of the operator's UI language.
export const commonModels = [
  { id: "qwen3.8-flash", name: "千问 3.8 轻量版" },
  { id: "qwen3.7-plus", name: "千问 3.7 增强版" },
  { id: "qwen3.7-flash", name: "千问 3.7 轻量版" },
  { id: "qwen3.6-plus", name: "千问 3.6 增强版" },
  { id: "qwen3.6-flash", name: "千问 3.6 轻量版" },
  { id: "qwen3.5-plus", name: "千问 3.5 增强版" },
  { id: "qwen3.5-flash", name: "千问 3.5 轻量版" },
];

export const flagshipModels = [
  { id: "qwen3.8-max", name: "千问 3.8 旗舰版" },
  { id: "qwen3.7-max", name: "千问 3.7 旗舰版" },
  { id: "qwen4-max", name: "千问 4 旗舰版" },
];

export function presetOptions(draft: CatalogModel[]) {
  // A first-time catalog opens with one placeholder. Never discard a partially edited row.
  const first = draft[0];
  const current =
    draft.length === 1 &&
    first?.id === "" &&
    first.name === "" &&
    first.enabled &&
    !first.replacement &&
    first.input?.length === 1 &&
    first.input[0] === "text"
      ? []
      : draft;
  const existing = new Set(current.map((model) => model?.id?.trim()));
  const remaining = Math.max(0, catalogLimit - current.length);
  const missing = commonModels.filter(({ id }) => !existing.has(id));
  return {
    remaining,
    common: missing.slice(0, remaining),
    flagship: flagshipModels.filter(({ id }) => !existing.has(id)),
    append(choices: typeof commonModels): CatalogModel[] {
      return [
        ...current,
        ...choices.slice(0, remaining).map(
          (choice): CatalogModel => ({
            ...choice,
            enabled: true,
            replacement: null,
            input: ["text"],
          }),
        ),
      ];
    },
  };
}
