import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import CompanyModelsPanel from "./index";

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
  state.publish.mockRejectedValue(new Error("model validation failed"));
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
  await screen.findByRole("alert");
  expect(screen.getByLabelText("companyModels.version")).toHaveValue("v2");
  expect(state.overview).toHaveBeenCalledTimes(1);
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
