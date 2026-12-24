import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import CompanyModelsPanel from "./index";
import { presetOptions } from "./catalogPresets";

const state = vi.hoisted(() => ({
  overview: vi.fn(),
  keys: vi.fn(),
  addKey: vi.fn(),
  publish: vi.fn(),
  quotas: vi.fn(),
  t: (key: string, args?: { value?: string; seconds?: number }) =>
    key === "companyModels.quota.period"
      ? `${args?.value}/${args?.seconds}s`
      : key,
}));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: state.t }) }));
vi.mock("../../hooks/useServerTimezone", () => ({
  useServerTimezone: () => "Asia/Shanghai",
}));
vi.mock("../../api/modules/companyModels", () => ({ companyModelsApi: state }));
vi.mock("./CustomerGrant", () => ({ default: () => null }));

beforeEach(() => {
  vi.clearAllMocks();
  state.publish.mockResolvedValue(undefined);
  state.keys.mockResolvedValue({ keys: [], total: 0, offset: 0, limit: 25 });
  state.overview.mockResolvedValue({ keys: [], catalog: null, releases: [] });
});

it("keeps an unsuccessful key draft for correction and clears the secret after saving", async () => {
  const onDirty = vi.fn();
  state.addKey
    .mockRejectedValueOnce(new Error("validation failed"))
    .mockResolvedValueOnce(undefined);
  render(<CompanyModelsPanel onDirty={onDirty} />);
  fireEvent.click(
    await screen.findByRole("button", { name: "companyModels.addKey" }),
  );
  fireEvent.change(screen.getByLabelText("companyModels.keyId"), {
    target: { value: "12345" },
  });
  fireEvent.change(screen.getByLabelText("companyModels.workspace"), {
    target: { value: "ws-fiction" },
  });
  fireEvent.change(screen.getByLabelText("API Key"), {
    target: { value: "sk-test-fiction" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "companyModels.validateSave" }),
  );
  await waitFor(() => expect(state.addKey).toHaveBeenCalledTimes(1));
  await screen.findByRole("alert");
  expect(screen.getByLabelText("API Key")).toHaveValue("sk-test-fiction");
  expect(onDirty).toHaveBeenCalledWith(true);
  fireEvent.click(
    screen.getByRole("button", { name: "companyModels.validateSave" }),
  );
  await waitFor(() => expect(state.addKey).toHaveBeenCalledTimes(2));
  await waitFor(() =>
    expect(screen.queryByLabelText("API Key")).not.toBeInTheDocument(),
  );
  expect(state.addKey.mock.calls[1][0]).toMatchObject({
    key_id: "12345",
    workspace: "ws-fiction",
    region: "cn-beijing",
  });
  expect(state.overview).toHaveBeenCalledTimes(2);
});

it("uses a new version while retaining the published catalog when publishing fails", async () => {
  state.overview.mockResolvedValue({
    keys: [],
    releases: [],
    catalog: {
      version: "v1",
      default_model: "model-one",
      models: [
        {
          id: "model-one",
          name: "Model one",
          enabled: true,
          input: ["text"],
          replacement: null,
        },
      ],
    },
  });
  state.publish.mockRejectedValue(
    new Error(
      JSON.stringify({
        error: {
          code: "COMPANY_MODEL_UNAVAILABLE",
          details: { validation_model: "model-one" },
        },
      }),
    ),
  );
  render(<CompanyModelsPanel onDirty={vi.fn()} />);
  fireEvent.click(
    await screen.findByRole("tab", { name: "companyModels.catalog" }),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "companyModels.editCatalog" }),
  );
  expect(screen.getByLabelText("companyModels.version")).toHaveValue("");
  fireEvent.change(screen.getByLabelText("companyModels.version"), {
    target: { value: "v2" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "companyModels.publish" }),
  );
  await waitFor(() => expect(state.publish).toHaveBeenCalledTimes(1));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "companyModels.modelCheckFailed",
  );
  expect(screen.getByLabelText("companyModels.version")).toHaveValue("v2");
  expect(state.overview).toHaveBeenCalledTimes(1);
});

const presetIds = [
  "qwen4-max",
  "qwen3.8-max",
  "qwen3.7-max",
  "qwen3.7-plus",
  "qwen3.6-plus",
  "qwen3.5-plus",
  "qwen3.8-flash",
  "qwen3.7-flash",
  "qwen3.6-flash",
  "qwen3.5-flash",
];

it("starts a fresh catalog with ten models and allows a manual default", async () => {
  render(<CompanyModelsPanel onDirty={vi.fn()} />);
  fireEvent.click(
    await screen.findByRole("tab", { name: "companyModels.catalog" }),
  );
  fireEvent.click(screen.getByText("companyModels.editCatalog"));
  expect(
    screen
      .getAllByLabelText<HTMLInputElement>("companyModels.modelId")
      .map((input) => input.value),
  ).toEqual(presetIds);
  expect(screen.getByText("千问 4 旗舰版")).toBeInTheDocument();
  expect(state.publish).not.toHaveBeenCalled();
  fireEvent.mouseDown(screen.getByLabelText("companyModels.default"));
  fireEvent.click(await screen.findByText("千问 3.7 增强版"));
  fireEvent.change(screen.getByLabelText("companyModels.version"), {
    target: { value: "v1" },
  });
  fireEvent.click(screen.getByText("companyModels.publish"));
  await waitFor(() => expect(state.publish).toHaveBeenCalledTimes(1));
  expect(state.publish.mock.calls[0][0].default_model).toBe("qwen3.7-plus");
}, 30000);

it("applies priority only on request and preserves disabled and custom models", async () => {
  const onDirty = vi.fn();
  const saved = [
    {
      id: "qwen3.7-plus",
      name: "现有默认",
      input: ["text", "image"],
      enabled: true,
      replacement: null,
    },
    {
      id: "qwen4-max",
      name: "保留停用",
      input: ["text"],
      enabled: false,
      replacement: "qwen3.7-plus",
    },
    {
      id: "custom",
      name: "自定义",
      input: ["text", "image"],
      enabled: true,
      replacement: null,
    },
  ];
  state.overview.mockResolvedValue({
    keys: [],
    releases: [],
    catalog: { version: "v1", default_model: saved[0].id, models: saved },
  });
  render(<CompanyModelsPanel onDirty={onDirty} />);
  fireEvent.click(
    await screen.findByRole("tab", { name: "companyModels.catalog" }),
  );
  fireEvent.click(screen.getByText("companyModels.editCatalog"));
  fireEvent.change(screen.getByLabelText("companyModels.version"), {
    target: { value: "v2" },
  });
  expect(
    screen.getByLabelText("companyModels.default").closest(".ant-select"),
  ).toHaveTextContent("现有默认");
  const add = screen
    .getByText("companyModels.applyPriority")
    .closest("button")!;
  fireEvent.click(add);
  expect(add).toBeDisabled();
  expect(screen.getAllByLabelText("companyModels.modelId")).toHaveLength(11);
  expect(screen.getByText("千问 3.8 旗舰版")).toBeInTheDocument();
  expect(onDirty).toHaveBeenCalledWith(true);
  expect(state.publish).not.toHaveBeenCalled();

  // The operator may still remove a newly suggested model before publication.
  fireEvent.click(screen.getAllByText("companyModels.remove")[2]);
  expect(screen.queryByDisplayValue("qwen3.7-max")).not.toBeInTheDocument();
  expect(add).toBeEnabled();
  fireEvent.click(screen.getByText("companyModels.publish"));
  await waitFor(() => expect(state.publish).toHaveBeenCalledTimes(1));
  const published = state.publish.mock.calls[0][0];
  expect(published.version).toBe("v2");
  expect(published.default_model).toBe("qwen3.8-max");
  expect(published.models).toHaveLength(10);
  expect(published.models).toEqual(expect.arrayContaining(saved));
  expect(published.models[1]).toEqual({
    id: "qwen3.8-max",
    name: "千问 3.8 旗舰版",
    input: ["text"],
    enabled: true,
    replacement: null,
  });
}, 30000);

it("recommends an enabled model from the highest tier and respects preferences within it", () => {
  const fresh = presetOptions([]).values;
  expect(fresh.default_model).toBe("qwen4-max");
  expect(fresh.models.map(({ id }) => id)).toEqual(presetIds);
  const prefer = presetOptions(fresh.models, "qwen3.7-max").values;
  expect(prefer.default_model).toBe("qwen3.7-max");
  expect(prefer.models[0].id).toBe(prefer.default_model);
  expect(presetOptions(prefer.models, prefer.default_model).changed).toBe(
    false,
  );
  const disableFirst = (count: number) =>
    fresh.models.map((model, index) => ({ ...model, enabled: index >= count }));
  expect(presetOptions(disableFirst(3), "qwen4-max").values.default_model).toBe(
    "qwen3.7-plus",
  );
  expect(
    presetOptions(disableFirst(3), "qwen3.6-plus").values.default_model,
  ).toBe("qwen3.6-plus");
  expect(presetOptions(disableFirst(6)).values.default_model).toBe(
    "qwen3.8-flash",
  );
  expect(presetOptions(disableFirst(10)).values.default_model).toBe("");
  const custom = [
    "mine",
    "qwen-max-latest",
    "qwen3-max",
    "QWEN3.9-PLUS",
    "other",
  ].map((id) => ({ ...fresh.models[0], id }));
  const mixed = [...disableFirst(3), ...custom];
  const ranked = presetOptions(mixed).values;
  expect(ranked.default_model).toBe("qwen3-max");
  expect(ranked.models.filter((m) => m.enabled).map((m) => m.id)).toEqual([
    "qwen3-max",
    "qwen-max-latest",
    ...presetIds.slice(3, 6),
    "QWEN3.9-PLUS",
    ...presetIds.slice(6),
    "mine",
    "other",
  ]);
  expect(presetOptions(mixed, "qwen-max-latest").values.default_model).toBe(
    "qwen-max-latest",
  );
});

it("prefers text-capable choices even over a saved flagship and skips unfinished rows", () => {
  const { models } = presetOptions([]).values;
  models[0].input = ["image"];
  expect(presetOptions(models, models[0].id).values.default_model).toBe(
    "qwen3.8-max",
  );
  models[1].enabled = false;
  models[2].enabled = false;
  expect(presetOptions(models, models[0].id).values.default_model).toBe(
    "qwen3.7-plus",
  );
  models.forEach((model) => {
    model.input = ["image"];
  });
  expect(presetOptions(models, models[0].id).values.default_model).toBe("");
  const pending = { enabled: true, input: ["text"] } as (typeof models)[number];
  expect(presetOptions([pending, ...models]).values.default_model).toBe("");
});

it("lets an operator repair an image-only catalog before publishing", async () => {
  const model = { ...presetOptions([]).values.models[0], input: ["image"] };
  state.overview.mockResolvedValue({
    keys: [],
    releases: [],
    catalog: { version: "v1", default_model: model.id, models: [model] },
  });
  render(<CompanyModelsPanel onDirty={vi.fn()} />);
  fireEvent.click(
    await screen.findByRole("tab", { name: "companyModels.catalog" }),
  );
  fireEvent.click(screen.getByText("companyModels.editCatalog"));
  fireEvent.change(screen.getByLabelText("companyModels.version"), {
    target: { value: "v2" },
  });
  fireEvent.click(screen.getByText("companyModels.publish"));
  expect(
    await screen.findByText("companyModels.defaultUnavailable"),
  ).toBeInTheDocument();
  expect(state.publish).not.toHaveBeenCalled();

  fireEvent.mouseDown(screen.getByLabelText("companyModels.input"));
  fireEvent.click(await screen.findByText("companyModels.text"));
  fireEvent.click(screen.getByText("companyModels.publish"));
  await waitFor(() => expect(state.publish).toHaveBeenCalledTimes(1));
  expect(state.publish.mock.calls[0][0]).toMatchObject({
    version: "v2",
    default_model: model.id,
    models: [{ ...model, input: ["image", "text"] }],
  });
}, 30000);

it("replaces just the initial blank row and respects capacity", () => {
  const blank = {
    id: "",
    name: "",
    input: ["text"] as ["text"],
    enabled: true,
    replacement: null,
  };
  const fresh = presetOptions([blank]);
  expect(fresh.values.models.map(({ id }) => id)).toEqual(presetIds);
  expect(presetOptions(fresh.values.models).count).toBe(0);
  const partial = { ...blank, name: "草稿" };
  expect(presetOptions([partial]).values.models).toContainEqual(partial);
  const nearlyFull = presetOptions(
    Array.from({ length: 29 }, (_, n) => ({ ...blank, id: "mine-" + n })),
  );
  expect(nearlyFull.count).toBe(1);
  expect(nearlyFull.values.default_model).toBe("qwen4-max");
  const full = presetOptions(nearlyFull.values.models, "mine-1");
  expect(full.remaining).toBe(0);
  expect(full.count).toBe(0);
  expect(full.values.models).toHaveLength(30);
  expect(full.changed).toBe(true);
  expect(full.values.default_model).toBe("qwen4-max");
});

it("checks the selected model on demand and clears stale limits on refresh", async () => {
  state.overview.mockResolvedValue({
    keys: [],
    releases: [],
    catalog: {
      version: "v1",
      default_model: "model-one",
      models: [{ id: "model-one", name: "Model one", enabled: true }],
    },
  });
  state.quotas
    .mockResolvedValueOnce({
      status: "ok",
      checked_at: 1700000000,
      snapshot: {
        model: "model-one",
        workspace_id: "ws-fiction",
        model_limit: {
          request_limit: 0,
          request_limit_period: 1,
          usage_limit: 500,
          usage_limit_period: 6,
          usage_limit_field: "total_tokens",
          async_user_queue_limit: null,
          async_user_concurrency_limit: 20,
        },
        workspace_limit: null,
      },
    })
    .mockResolvedValueOnce({ status: "unconfigured" })
    .mockRejectedValueOnce(new Error("secret provider detail"));
  render(<CompanyModelsPanel onDirty={vi.fn()} />);
  const tab = await screen.findByRole("tab", { name: "companyModels.catalog" });
  fireEvent.click(tab);
  expect(state.quotas).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("button", { name: "companyModels.quota.view" }),
  );
  expect(state.quotas).toHaveBeenCalledWith("model-one");
  const dialog = within(await screen.findByRole("dialog"));
  await waitFor(() => expect(dialog.getByText("500/6s")).toBeVisible());
  expect(dialog.getByText("0/1s")).toBeVisible();
  expect(
    dialog.getByText("companyModels.quota.workspaceMissing"),
  ).toBeVisible();
  expect(dialog.getByText("companyModels.quota.unset")).toBeVisible();
  const refresh = () =>
    fireEvent.click(
      dialog.getByRole("button", { name: "companyModels.refresh" }),
    );
  refresh();
  expect(
    await dialog.findByText("companyModels.quota.unconfigured"),
  ).toBeVisible();
  expect(dialog.queryByText("500/6s")).toBeNull();
  refresh();
  expect(
    await dialog.findByText("companyModels.quota.unavailable"),
  ).toBeVisible();
  expect(dialog.queryByText("secret provider detail")).toBeNull();
  fireEvent.click(
    dialog.getByRole("button", { name: "companyModels.quota.close" }),
  );
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(tab).toHaveAttribute("aria-selected", "true");
});
