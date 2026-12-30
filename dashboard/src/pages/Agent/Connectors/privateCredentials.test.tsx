import {
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { request } from "../../../api/request";
import {
  connectorsApi,
  type ConnectorCatalogEntry,
} from "../../../api/modules/connectors";
import { useConnectorInstances } from "./useConnectors";
import { ConnectorConfigDrawer } from "./index";
import { draftStorageKey } from "../../../utils/formDraft";
import { message } from "@/utils/antdMessage";
import { ConnectorInstanceCard } from "./ConnectorInstanceCard";

vi.mock("../../../api/request", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../../api/request")>()),
  request: vi.fn(),
}));
vi.mock("@/utils/antdMessage", () => ({
  message: { success: vi.fn(), warning: vi.fn(), error: vi.fn() },
}));

const entry: ConnectorCatalogEntry = {
  kind: "qcc-open",
  name: "企查查开放平台",
  description: "公开信息查询",
  category: "professional",
  phase: "available",
  mcp_mode: "private",
  auth_kind: "custom_fields",
  doc_url: "",
  color: "",
  icon: "",
  credential_fields: ["app_key", "secret_key"].map((key) => ({
    key,
    label: key,
    secret: true,
    field_type: "password",
    required: true,
  })),
};

const saved = {
  instance_id: "mine",
  owner_user_id: 7,
  can_manage: true,
  has_credentials: true,
  display_name: "我的公开查询",
  kind: entry.kind,
  status: "active",
  shared: false,
  mcp_server_name: "",
  created_at: 0,
  updated_at: 0,
};

beforeEach(() => {
  // jsdom cannot measure the scrollbar pseudo-element used by Ant Design drawers.
  const style = window.getComputedStyle.bind(window);
  vi.stubGlobal("getComputedStyle", (element: Element) => style(element));
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
  vi.mocked(request).mockReset();
});

it("keeps private providers in resource management and out of general-purpose selection", async () => {
  const normal = { ...entry, kind: "qcc", mcp_mode: "gateway" };
  const catalog = [normal, entry, { ...entry, kind: "qxy-open" }];
  vi.mocked(request).mockImplementation(async (url) =>
    url === "/connectors/catalog" ? catalog : [],
  );
  expect(await connectorsApi.catalog()).toEqual([normal]);
  await connectorsApi.listInstances("agent");
  expect(request).toHaveBeenCalledWith("/connector-instances", {
    headers: { "X-Octop-Agent-Id": "agent" },
  });
  const { result } = renderHook(useConnectorInstances);
  await waitFor(() => expect(result.current.catalog).toEqual(catalog));
  expect(request).toHaveBeenCalledWith(
    "/connector-instances?include_private=true",
  );
});

it("saves only a sealed OpenCPAi grant from the read-only authorization popup", async () => {
  const replace = vi.fn();
  vi.stubGlobal(
    "open",
    vi.fn().mockReturnValue({
      location: { replace },
      close: vi.fn(),
      focus: vi.fn(),
    }),
  );
  vi.mocked(request).mockImplementation(async (url) => {
    if (url === "/connectors/oauth/start")
      return {
        authorize_url: "https://api.opencpai.com/authorize",
        state_id: "state",
      };
    if (url === "/connectors/oauth/pending/state")
      return { kind: "opencpai", tokens: { oauth_grant: "sealed" } };
    return {};
  });
  const onSaved = vi.fn();
  render(
    <ConnectorConfigDrawer
      entry={{
        ...entry,
        kind: "opencpai",
        name: "审小匠知识库",
        auth_kind: "oauth2",
        oauth_ready: true,
        credential_fields: [],
      }}
      instance={null}
      open
      onSaved={onSaved}
      onClose={vi.fn()}
    />,
  );
  expect(screen.queryByText(/Token/)).toBeNull();
  expect(screen.queryByRole("switch")).toBeNull();
  expect(screen.getByText("common.save").closest("button")).toBeDisabled();
  fireEvent.click(screen.getByText("一键授权"));
  await waitFor(() =>
    expect(replace).toHaveBeenCalledWith("https://api.opencpai.com/authorize"),
  );
  window.dispatchEvent(
    new MessageEvent("message", {
      origin: window.location.origin,
      data: { type: "octop:connector-oauth", state_id: "state" },
    }),
  );
  await waitFor(() => expect(onSaved).toHaveBeenCalled());
  const create = vi
    .mocked(request)
    .mock.calls.find(([url]) => url === "/connector-instances");
  expect(JSON.parse(String(create?.[1]?.body))).toMatchObject({
    kind: "opencpai",
    credentials: { oauth_grant: "sealed" },
    shared: false,
    default_open: false,
  });
  expect(
    sessionStorage.getItem(draftStorageKey("connector:new:opencpai")),
  ).toBeNull();
});

it.each(["qcc-open", "qxy-open"])(
  "keeps %s keys private and labels local checks",
  async (kind) => {
    vi.mocked(request).mockResolvedValue({
      ok: true,
      local_only: true,
      tools: [],
    });
    render(
      <ConnectorConfigDrawer
        entry={{ ...entry, kind }}
        instance={null}
        open
        onSaved={vi.fn()}
        onClose={vi.fn()}
      />,
    );
    expect(screen.queryByRole("switch")).toBeNull();
    for (const field of ["app_key", "secret_key"]) {
      const input = screen.getByLabelText(field);
      expect(input).toHaveAttribute("type", "password");
      fireEvent.change(input, { target: { value: "fake-" + field } });
    }
    expect(
      sessionStorage.getItem(draftStorageKey("connector:new:" + kind)),
    ).toBeNull();
    fireEvent.click(screen.getByText("本地检查"));
    await waitFor(() =>
      expect(message.success).toHaveBeenCalledWith(
        expect.stringContaining("未验证接口权限"),
      ),
    );
    expect(screen.queryByText(/连接正常|探测成功/)).toBeNull();
    fireEvent.click(screen.getByText("common.save"));
    await waitFor(() =>
      expect(request).toHaveBeenCalledWith(
        "/connector-instances",
        expect.objectContaining({ method: "POST" }),
      ),
    );
    const create = vi
      .mocked(request)
      .mock.calls.find(([url]) => url === "/connector-instances");
    expect(JSON.parse(String(create?.[1]?.body))).toMatchObject({
      kind,
      credentials: { app_key: "fake-app_key", secret_key: "fake-secret_key" },
      shared: false,
      default_open: false,
    });
  },
);

it("keeps saved keys when editing a single field and ignores stale sharing flags", async () => {
  vi.mocked(request).mockResolvedValue({
    ...saved,
    shared: true,
    default_open: true,
    credentials_preview: {
      app_key_configured: true,
      secret_key_configured: true,
    },
  });
  render(
    <ConnectorConfigDrawer
      entry={entry}
      instance={saved}
      open
      onSaved={vi.fn()}
      onClose={vi.fn()}
    />,
  );
  await screen.findByDisplayValue(saved.display_name);
  fireEvent.change(screen.getByLabelText("secret_key"), {
    target: { value: "replacement" },
  });
  fireEvent.click(screen.getByText("common.save"));
  await waitFor(() =>
    expect(request).toHaveBeenCalledWith(
      "/connector-instances/mine",
      expect.objectContaining({ method: "PATCH" }),
    ),
  );
  const patch = vi
    .mocked(request)
    .mock.calls.find(([, opts]) => opts?.method === "PATCH");
  const body = JSON.parse(String(patch?.[1]?.body));
  expect(body.credentials).toEqual({ secret_key: "replacement" });
  expect(body).toMatchObject({ default_open: false, shared: false });
});

it("hides private drawers from chat and private instances from nonowners", () => {
  render(
    <>
      <ConnectorInstanceCard
        instance={saved}
        catalogEntry={entry}
        onEdit={vi.fn()}
        onChanged={vi.fn()}
      />
      <ConnectorConfigDrawer
        entry={entry}
        instance={null}
        open
        fromChat
        onSaved={vi.fn()}
        onClose={vi.fn()}
      />
    </>,
  );
  expect(screen.queryByText(saved.display_name)).toBeNull();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(request).not.toHaveBeenCalled();
});
