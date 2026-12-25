import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { request } from "../../api/request";
import TaxDesk from "./index";

vi.mock("../../api/request", () => ({
  request: vi.fn(),
  requestBlob: vi.fn(),
  requestUpload: vi.fn(),
}));
vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t }) };
});

const mount = () =>
  render(
    <MemoryRouter initialEntries={["/tax-desk"]}>
      <TaxDesk />
    </MemoryRouter>,
  );
const check = (
  response: (n: number, signal?: AbortSignal | null) => unknown,
) => {
  let n = 0;
  vi.mocked(request).mockImplementation(async (path, options) => {
    if (path.endsWith("/status")) {
      expect(options?.cache).toBe("no-store");
      return response(++n, options?.signal);
    }
    if (path.endsWith("/catalog")) return { scenarios: [] };
    return [];
  });
  return () => n;
};
const pending = {
  native: false,
  native_reason: "host_unavailable",
  calculator: true,
};
const ready = { native: true, calculator: true };

beforeEach(() => {
  vi.mocked(request).mockReset();
  vi.stubGlobal("_wails", { invoke: vi.fn() });
  vi.spyOn(navigator, "platform", "get").mockReturnValue("Win32");
  vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Windows");
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("waits for the desktop window to be ready without loading a legacy page", async () => {
  const count = check((n) => (n === 1 ? pending : ready));
  mount();
  expect(screen.getByText("taxDesk.nativeChecking")).toBeVisible();
  expect(
    await screen.findByTestId("advisor-surface", {}, { timeout: 5000 }),
  ).toBeVisible();
  expect(count()).toBe(2);
  expect(
    vi.mocked(request).mock.calls.some(([path]) => path.endsWith("/catalog")),
  ).toBe(false);
  fireEvent.focus(window);
  expect(count()).toBe(2);
}, 10000);

it.each([
  ["runtime_unavailable", "taxDesk.nativeRuntimeUnavailable"],
  ["not_local", "taxDesk.nativeNotLocal"],
])(
  "describes %s and waits for an explicit choice",
  async (reason, message) => {
    const count = check(() => ({ ...pending, native_reason: reason }));
    mount();
    expect(await screen.findByText(message)).toBeVisible();
    fireEvent.focus(window);
    expect(count()).toBe(1);
    expect(screen.queryByText("taxDesk.reports")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "taxDesk.connected" }));
    expect(await screen.findByText("taxDesk.reports")).toBeVisible();
    expect(screen.queryByTestId("advisor-surface")).toBeNull();
  },
  12000,
);

it("makes at most one additional status check when the tray is restored", async () => {
  const count = check(() => pending);
  mount();
  expect(
    await screen.findByText(
      "taxDesk.nativeHostUnavailable",
      {},
      { timeout: 8500 },
    ),
  ).toBeVisible();
  expect(count()).toBe(3);
  await act(async () => {
    fireEvent.focus(window);
    fireEvent(document, new Event("visibilitychange"));
  });
  expect(count()).toBe(4);
  await act(async () => {
    fireEvent.focus(window);
  });
  expect(count()).toBe(4);
  expect(screen.queryByTestId("advisor-surface")).toBeNull();
}, 13000);

it("defers the first check until shown and never rechecks on logout", async () => {
  const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
  const count = check(() => pending);
  mount();
  expect(count()).toBe(0);
  hidden.mockReturnValue(false);
  await act(async () => {
    fireEvent(document, new Event("visibilitychange"));
  });
  expect(count()).toBe(1);
  fireEvent(window, new Event("octop:auth-clearing"));
  await act(async () => {
    fireEvent.focus(window);
    await new Promise((r) => setTimeout(r, 600));
  });
  expect(count()).toBe(1);
}, 8000);

it("ignores a late response after the user chooses the linked view", async () => {
  let finish!: (v: unknown) => void;
  let aborted = false;
  check((n, signal) => {
    if (n !== 1) return ready;
    signal?.addEventListener("abort", () => {
      aborted = true;
    });
    return new Promise((resolve) => {
      finish = resolve;
    });
  });
  mount();
  fireEvent.click(screen.getByRole("button", { name: "taxDesk.connected" }));
  await act(async () => {
    finish(ready);
  });
  expect(aborted).toBe(true);
  expect(await screen.findByText("taxDesk.reports")).toBeVisible();
  expect(screen.queryByTestId("advisor-surface")).toBeNull();
}, 8000);

it("preserves non-Windows desktop fallback", async () => {
  vi.spyOn(navigator, "platform", "get").mockReturnValue("MacIntel");
  vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Macintosh");
  const count = check(() => pending);
  mount();
  expect(await screen.findByText("taxDesk.nativeFallback")).toBeVisible();
  expect(screen.getByText("taxDesk.reports")).toBeVisible();
  fireEvent.focus(window);
  expect(count()).toBe(1);
}, 8000);
