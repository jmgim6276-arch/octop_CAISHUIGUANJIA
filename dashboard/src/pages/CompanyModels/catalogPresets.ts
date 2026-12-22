import type { CatalogModel } from "../../api/modules/companyModels";

export const catalogLimit = 30;

// These names become customer-facing catalog data regardless of the operator's UI language.
const presets = [
  { id: "qwen4-max", name: "千问 4 旗舰版" },
  { id: "qwen3.8-max", name: "千问 3.8 旗舰版" },
  { id: "qwen3.7-max", name: "千问 3.7 旗舰版" },
  { id: "qwen3.7-plus", name: "千问 3.7 增强版" },
  { id: "qwen3.6-plus", name: "千问 3.6 增强版" },
  { id: "qwen3.5-plus", name: "千问 3.5 增强版" },
  { id: "qwen3.8-flash", name: "千问 3.8 轻量版" },
  { id: "qwen3.7-flash", name: "千问 3.7 轻量版" },
  { id: "qwen3.6-flash", name: "千问 3.6 轻量版" },
  { id: "qwen3.5-flash", name: "千问 3.5 轻量版" },
];

// Existing qwen3-max entries rank after 3.7, but are not added to the preset list.
const order = [...presets.map(({ id }) => id), "qwen3-max"];

function modelId(model: CatalogModel) {
  return model?.id?.trim().toLowerCase() ?? "";
}

function tier(model: CatalogModel) {
  const match = /^qwen(?:\d+(?:\.\d+)*)?-(max|plus)(?:-|$)/.exec(
    modelId(model),
  );
  switch (match?.[1]) {
    case "max":
      return 0;
    case "plus":
      return 1;
    default:
      return 2;
  }
}

function rank(model: CatalogModel) {
  const index = order.indexOf(modelId(model));
  return index < 0 ? order.length : index;
}

export function presetOptions(draft: CatalogModel[], preferred?: string) {
  // Replace a lone empty row, but keep partially edited or disabled rows.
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
  const existing = new Set(current.map(modelId));
  const remaining = Math.max(0, catalogLimit - current.length);
  const additions = presets
    .filter(({ id }) => !existing.has(id))
    .slice(0, remaining)
    .map(
      (choice): CatalogModel => ({
        ...choice,
        enabled: true,
        replacement: null,
        input: ["text"],
      }),
    );
  const models = [...current, ...additions];
  models.sort((a, b) => tier(a) - tier(b) || rank(a) - rank(b));
  const available = (model: CatalogModel) => model?.enabled && !!modelId(model);
  const supportsText = (model: CatalogModel) =>
    available(model) && model.input?.includes("text");
  const eligible = models.some(supportsText) ? supportsText : available;
  const firstEnabled = models.findIndex(eligible);
  const favorite = models.findIndex((m) => eligible(m) && m.id === preferred);
  if (
    firstEnabled >= 0 &&
    favorite > firstEnabled &&
    tier(models[favorite]) === tier(models[firstEnabled])
  ) {
    const [model] = models.splice(favorite, 1);
    models.splice(firstEnabled, 0, model);
  }
  const defaultModel = models[firstEnabled]?.id ?? "";
  return {
    remaining,
    count: additions.length,
    changed:
      defaultModel !== preferred || models.some((m, i) => m !== draft[i]),
    values: { models, default_model: defaultModel },
  };
}
