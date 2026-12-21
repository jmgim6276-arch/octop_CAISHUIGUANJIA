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

it("adds missing text models to the draft without replacing disabled models or the default", async () => {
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
      id: "qwen3.8-flash",
      name: "保留停用",
      input: ["text"],
      enabled: false,
      replacement: "qwen3.7-plus",
    },
  ];
  state.overview.mockResolvedValue({
    keys: [],
    releases: [],
    catalog: { version: "v1", default_model: saved[0].id, models: saved },
  });
  state.publish.mockResolvedValue(undefined);
  render(<CompanyModelsPanel onDirty={onDirty} />);
  fireEvent.click(
    await screen.findByRole("tab", { name: "companyModels.catalog" }),
  );
  fireEvent.click(screen.getByText("companyModels.editCatalog"));
  fireEvent.change(screen.getByLabelText("companyModels.version"), {
    target: { value: "v2" },
  });
  const add = screen.getByText("companyModels.addFallbacks").closest("button")!;
  fireEvent.click(add);
  expect(add).toBeDisabled();
  expect(screen.getAllByLabelText("companyModels.modelId")).toHaveLength(7);
  expect(screen.queryByDisplayValue("qwen3.8-max")).not.toBeInTheDocument();
  fireEvent.click(screen.getByText("companyModels.extraFlagships"));
  fireEvent.click(screen.getByText("千问 3.8 旗舰版"));
  expect(screen.getByDisplayValue("qwen3.8-max")).toBeInTheDocument();
  expect(screen.queryByDisplayValue("qwen3.7-max")).not.toBeInTheDocument();
  expect(screen.queryByDisplayValue("qwen4-max")).not.toBeInTheDocument();
  expect(onDirty).toHaveBeenCalledWith(true);
  expect(state.publish).not.toHaveBeenCalled();

  // The operator may still remove a newly suggested model before publication.
  fireEvent.click(screen.getAllByText("companyModels.remove")[2]);
  expect(screen.queryByDisplayValue("qwen3.7-flash")).not.toBeInTheDocument();
  expect(add).toBeEnabled();
  fireEvent.click(screen.getByText("companyModels.publish"));
  await waitFor(() => expect(state.publish).toHaveBeenCalledTimes(1));
  const published = state.publish.mock.calls[0][0];
  expect(published.version).toBe("v2");
  expect(published.default_model).toBe("qwen3.7-plus");
  expect(published.models.slice(0, 2)).toEqual(saved);
  expect(published.models.slice(2)).toEqual(
    [
      ["qwen3.6-plus", "千问 3.6 增强版"],
      ["qwen3.6-flash", "千问 3.6 轻量版"],
      ["qwen3.5-plus", "千问 3.5 增强版"],
      ["qwen3.5-flash", "千问 3.5 轻量版"],
      ["qwen3.8-max", "千问 3.8 旗舰版"],
    ].map(([id, name]) => ({
      id,
      name,
      input: ["text"],
      enabled: true,
      replacement: null,
    })),
  );
}, 30000);

it("replaces just the initial blank row, respects capacity and keeps flagship models opt-in", () => {
  const blank = {
    id: "",
    name: "",
    input: ["text"] as ["text"],
    enabled: true,
    replacement: null,
  };
  const fresh = presetOptions([blank]);
  const standard = fresh.append(fresh.common);
  expect(standard.map(({ id }) => id)).toEqual([
    "qwen3.8-flash",
    "qwen3.7-plus",
    "qwen3.7-flash",
    "qwen3.6-plus",
    "qwen3.6-flash",
    "qwen3.5-plus",
    "qwen3.5-flash",
  ]);
  expect(fresh.flagship.map(({ id }) => id)).toEqual([
    "qwen3.8-max",
    "qwen3.7-max",
    "qwen4-max",
  ]);
  expect(presetOptions(standard).common).toHaveLength(0);
  const partial = { ...blank, name: "草稿" };
  expect(presetOptions([partial]).append(fresh.common)[0]).toEqual(partial);
  const nearlyFull = presetOptions(
    Array.from({ length: 29 }, (_, n) => ({ ...blank, id: "mine-" + n })),
  );
  expect(nearlyFull.common).toHaveLength(1);
  const full = presetOptions(nearlyFull.append(fresh.common));
  expect(full.remaining).toBe(0);
  expect(full.common).toHaveLength(0);
  expect(full.append(fresh.flagship)).toHaveLength(30);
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
