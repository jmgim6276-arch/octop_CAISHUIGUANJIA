import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { cleanup } from "@testing-library/react";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { authApi, type OctopUser } from "../../api/modules/auth";
import {
  advisorApi,
  type HostAction,
  type SurfaceCommand,
} from "../../api/modules/taxAdvisor";
import { programUpdatesApi } from "../../api/modules/programUpdates";
import { clearAuthToken } from "../../api/request";
import { CurrentUserProvider } from "../../hooks/useCurrentUser";
import { applyGuestLocale } from "../../utils/locale";
import { Embedded } from "./Embedded";

const { t } = vi.hoisted(() => ({ t: (key: string) => key }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t }) }));
vi.mock("../../api/request", () => ({
  clearAuthToken: vi.fn(),
  request: vi.fn(),
}));
vi.mock("../../utils/locale", () => ({ applyGuestLocale: vi.fn() }));

const user: OctopUser = {
  id: 5,
  username: "qa-member",
  display_name: "验收测试",
  role: "user",
  locale: "zh",
  company_auth_mode: "client",
};
const onArchive = vi.fn(),
  onCloud = vi.fn();
let ops: string[];
let width: number;
const receipt = { ok: true as const };
type Answer = typeof receipt & { host_action?: HostAction };
let respond: (frame: SurfaceCommand) => Promise<Answer>;

function view(visible = true, who = user) {
  return (
    <MemoryRouter initialEntries={["/tax-desk"]}>
      <CurrentUserProvider user={who} setUser={vi.fn()}>
        <Routes>
          <Route
            path="/tax-desk"
            element={
              <Embedded
                visible={visible}
                customer=""
                reconnect={0}
                onCloud={onCloud}
                onArchive={onArchive}
              />
            }
          />
          <Route path="/login" element={<h1>signed out</h1>} />
          <Route path="/company-membership" element={<h1>member details</h1>} />
        </Routes>
      </CurrentUserProvider>
    </MemoryRouter>
  );
}

function nativeClick(action: HostAction) {
  respond = async ({ op }) =>
    op === "place" ? { ...receipt, host_action: action } : receipt;
  width -= 5;
  fireEvent(window, new Event("resize"));
}

beforeEach(() => {
  vi.clearAllMocks();
  ops = [];
  width = 725;
  respond = async () => receipt;
  vi.stubGlobal("__kxczAdvisorHostKey", "f".repeat(64));
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
    () => new DOMRect(80, 44, width, 400),
  );
  vi.spyOn(advisorApi, "surface").mockImplementation((_, frame) => {
    ops.push(frame.op);
    return respond(frame);
  });
  vi.spyOn(advisorApi, "cloud").mockResolvedValue({ state: "connected" });
  vi.spyOn(authApi, "logout").mockResolvedValue(undefined);
  vi.spyOn(programUpdatesApi, "check").mockResolvedValue({
    phase: "idle",
    current_version: "1.0.6",
    desktop: true,
    downloaded: 0,
    size: 0,
    release: null,
  });
  vi.spyOn(programUpdatesApi, "apply").mockResolvedValue(undefined);
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

async function visible(text: string) {
  await waitFor(() => expect(screen.getByText(text)).toBeVisible(), {
    timeout: 4500,
  });
}

async function mounted(who = user) {
  const page = render(view(true, who));
  await waitFor(() => expect(advisorApi.cloud).toHaveBeenCalledOnce(), {
    timeout: 5000,
  });
  return page;
}

it("waits for the native window to hide before showing this member's profile", async () => {
  await mounted();
  let release!: (reply: Answer) => void;
  nativeClick("account");
  const click = respond;
  respond = (frame) =>
    frame.op === "hide"
      ? new Promise((done) => {
          release = done;
        })
      : click(frame);
  await waitFor(() => expect(ops).toContain("hide"));
  expect(screen.queryByRole("dialog")).toBeNull();
  await act(async () => release(receipt));
  await visible("qa-member");
  expect(screen.getByText("验收测试")).toBeVisible();
  const link = screen.getByRole("link", {
    name: "companyMembership.myMembership",
  });
  expect(link).toHaveAttribute("href", "/company-membership");
  fireEvent.click(link);
  expect(await screen.findByText("member details")).toBeVisible();
  expect(ops.at(-1)).toBe("close");
}, 20000);

it("checks only the company program and reports that no release is available", async () => {
  await mounted();
  nativeClick("updates");
  await visible("taxDesk.hostNoUpdate");
  expect(programUpdatesApi.check).toHaveBeenCalledOnce();
  expect(programUpdatesApi.apply).not.toHaveBeenCalled();
}, 20000);

it("offers no installer action even when an update is ready", async () => {
  vi.mocked(programUpdatesApi.check).mockResolvedValue({
    phase: "ready",
    current_version: "1.0.6",
    desktop: true,
    downloaded: 10,
    size: 10,
    release: { version: "1.0.7", build: "b".repeat(64), notes: "test release" },
  });
  await mounted();
  nativeClick("updates");
  await visible("test release");
  expect(screen.queryByText("programUpdates.restart")).toBeNull();
  expect(programUpdatesApi.apply).not.toHaveBeenCalled();
}, 20000);

it("does not fetch a company release for a local session", async () => {
  await mounted({ ...user, company_auth_mode: "local" });
  nativeClick("updates");
  await visible("taxDesk.hostUpdatesUnavailable");
  expect(programUpdatesApi.check).not.toHaveBeenCalled();
}, 20000);

it("refreshes the same cloud lease without reopening the native window", async () => {
  await mounted();
  nativeClick("refresh");
  await waitFor(() => expect(advisorApi.cloud).toHaveBeenCalledTimes(2));
  expect(vi.mocked(advisorApi.cloud).mock.calls[1]).toEqual(
    vi.mocked(advisorApi.cloud).mock.calls[0],
  );
  expect(ops.filter((op) => op === "mount")).toHaveLength(1);
  expect(ops).not.toContain("hide");
}, 20000);

it("cancels logout, restores the existing view and logs out only after confirmation", async () => {
  await mounted();
  nativeClick("logout");
  await visible("taxDesk.hostLogoutConfirm");
  respond = async () => receipt;
  fireEvent.click(screen.getByRole("button", { name: "common.cancel" }));
  await waitFor(
    () => expect(ops.filter((v) => v === "place")).toHaveLength(2),
    { timeout: 4000 },
  );
  expect(authApi.logout).not.toHaveBeenCalled();
  expect(clearAuthToken).not.toHaveBeenCalled();
  nativeClick("logout");
  fireEvent.click(await screen.findByRole("button", { name: "auth.logout" }));
  expect(await screen.findByText("signed out")).toBeVisible();
  expect(authApi.logout).toHaveBeenCalledOnce();
  expect(clearAuthToken).toHaveBeenCalledOnce();
  expect(applyGuestLocale).toHaveBeenCalledOnce();
}, 20000);

it.each(["hidden", "logout", "switch", "unknown"])(
  "drops invalid or stale commands (%s)",
  async (reason) => {
    const page = await mounted();
    let release!: (reply: Answer) => void;
    respond = (frame) =>
      frame.op === "place"
        ? new Promise((done) => {
            release = done;
          })
        : Promise.resolve(receipt);
    width -= 10;
    fireEvent(window, new Event("resize"));
    await waitFor(() => expect(ops).toContain("place"));
    if (reason === "hidden") page.rerender(view(false));
    if (reason === "logout")
      fireEvent(window, new Event("octop:auth-clearing"));
    if (reason === "switch")
      page.rerender(view(true, { ...user, id: 6, username: "second" }));
    await act(async () =>
      release({
        ...receipt,
        host_action:
          reason === "unknown" ? ("/admin/users" as HostAction) : "logout",
      }),
    );
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(authApi.logout).not.toHaveBeenCalled();
    expect(programUpdatesApi.check).not.toHaveBeenCalled();
    if (reason === "unknown") expect(ops).not.toContain("hide");
  },
  20000,
);

it("retries an interrupted heartbeat on the same lease without another mount", async () => {
  await mounted();
  let retries = 0;
  respond = async (frame) => {
    if (frame.op === "heartbeat" && retries++ === 0)
      throw new Error("transient");
    return receipt;
  };
  fireEvent.focus(window);
  await waitFor(() => expect(retries).toBeGreaterThanOrEqual(2));
  const calls = vi
    .mocked(advisorApi.surface)
    .mock.calls.map(([, frame]) => frame);
  expect(calls.filter((frame) => frame.op === "mount")).toHaveLength(1);
  const beats = calls.filter((frame) => frame.op === "heartbeat");
  expect(beats[0]).toEqual(beats[1]);
  expect(ops).not.toContain("close");
  expect(screen.queryByText("taxDesk.nativeDisconnected")).toBeNull();
}, 12000);

it("requires a user action before replacing a lost surface and reauthorizes it once", async () => {
  await mounted();
  respond = async (frame) => {
    if (frame.op === "heartbeat") throw new Error("expired");
    return receipt;
  };
  fireEvent.focus(window);
  await visible("taxDesk.nativeDisconnected");
  fireEvent.focus(window);
  expect(ops).not.toContain("close");
  expect(ops.filter((op) => op === "mount")).toHaveLength(1);
  respond = async () => receipt;
  fireEvent.click(screen.getByRole("button", { name: "taxDesk.nativeReopen" }));
  await waitFor(() => expect(advisorApi.cloud).toHaveBeenCalledTimes(2), {
    timeout: 5000,
  });
  const auth = vi.mocked(advisorApi.cloud).mock.calls;
  expect(auth[0][1]).not.toBe(auth[1][1]);
  expect(ops.filter((op) => op === "mount")).toHaveLength(2);
  expect(ops.filter((op) => op === "close")).toHaveLength(1);
}, 14000);

it("will not retry or recreate a failed lease after the account is cleared", async () => {
  await mounted();
  respond = async (frame) => {
    if (frame.op === "heartbeat") throw new Error("expired");
    return receipt;
  };
  fireEvent.focus(window);
  await visible("taxDesk.nativeDisconnected");
  fireEvent(window, new Event("octop:auth-clearing"));
  fireEvent.focus(window);
  expect(screen.queryByText("taxDesk.nativeReopen")).toBeNull();
  expect(ops.filter((op) => op === "mount")).toHaveLength(1);
  expect(advisorApi.cloud).toHaveBeenCalledTimes(1);
}, 12000);
