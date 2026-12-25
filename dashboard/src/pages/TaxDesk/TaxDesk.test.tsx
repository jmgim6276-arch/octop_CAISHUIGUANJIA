import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { request, requestUpload } from "../../api/request";
import { Annual } from "./Annual";
import TaxDesk from "./index";

vi.mock("../../api/request", () => ({
  request: vi.fn(),
  requestBlob: vi.fn(),
  requestUpload: vi.fn(),
}));
vi.mock("react-i18next", () => {
  const t = (k: string) => k;
  return { useTranslation: () => ({ t }) };
});

const result = {
  monthly_salary: 28000,
  annual_salary: 336000,
  bonus: 144000,
  tax: 38550,
  net: 395850,
  method: "separate",
  savings: 17130,
  merged_tax: 55680,
  separate_tax: 38550,
  contributions: 45600,
  deductions: 129600,
  notes: [],
  engine_version: "test",
};
const click = (key: string) =>
  fireEvent.click(screen.getByRole("button", { name: "taxDesk." + key }));

describe("tax desk", () => {
  beforeEach(() => {
    vi.mocked(request).mockReset();
    vi.mocked(requestUpload).mockReset();
  });
  it("archives only the confirmed inputs and invalidates the comparison after an edit", async () => {
    vi.mocked(request)
      .mockResolvedValueOnce(result)
      .mockResolvedValueOnce({ id: "report" });
    render(
      <MemoryRouter>
        <Annual cid="customer-1" openReports={vi.fn()} />
      </MemoryRouter>,
    );
    click("sample");
    click("calculate");
    expect(await screen.findByText("taxDesk.confirmRequired")).toBeVisible();
    expect(request).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("checkbox"));
    click("calculate");
    expect(await screen.findByText("395,850.00")).toBeVisible();
    click("archive");
    expect(await screen.findByText("taxDesk.saved")).toBeVisible();
    const calls = vi.mocked(request).mock.calls;
    expect(calls.map((call) => call[0])).toEqual([
      "/tax-desk/annual",
      "/tax-desk/reports",
    ]);
    const plan = JSON.parse(String(calls[0][1]?.body));
    expect(plan).toMatchObject({
      gross: 480000,
      confirmed: true,
      social: 2200,
      fund: 1600,
      special: 2000,
    });
    expect(JSON.parse(String(calls[1][1]?.body))).toEqual({
      customer_id: "customer-1",
      plan,
    });
    fireEvent.change(screen.getByLabelText("taxDesk.gross"), {
      target: { value: "400000" },
    });
    await waitFor(() => expect(screen.getByRole("checkbox")).not.toBeChecked());
    expect(screen.queryByText("395,850.00")).toBeNull();
  }, 20000);
  it("keeps the tax advisor sections, original customer archive without a secondary launch button", async () => {
    vi.mocked(request).mockResolvedValue([]);
    render(
      <MemoryRouter initialEntries={["/tax-desk"]}>
        <TaxDesk />
      </MemoryRouter>,
    );
    expect(
      await screen.findByText("taxDesk.calculatorUnavailable"),
    ).toBeVisible();
    expect(
      screen.getByRole("heading", { name: "taxDesk.title" }),
    ).toBeVisible();
    expect(screen.queryByRole("button", { name: "taxDesk.open" })).toBeNull();
    for (const key of ["smart-tax", "financial", "invoice", "reports"]) {
      expect(
        screen.getByRole("button", { name: "taxDesk." + key }),
      ).toBeVisible();
    }
    expect(screen.queryByText("taxDesk.nativeFallback")).toBeNull();
    expect(screen.queryByText("taxDesk.nativeCheckFailed")).toBeNull();
    click("reports");
    expect(await screen.findByText("taxDesk.noReports")).toBeVisible();
  }, 20000);
  it.each([
    ["offline", "taxDesk.nativeRequestFailed"],
    ["missing", "taxDesk.nativeUnknown"],
  ])(
    "keeps the Windows full view on %s until manual retry",
    async (reason, message) => {
      vi.stubGlobal("_wails", { invoke: vi.fn() });
      const platform = vi
        .spyOn(navigator, "platform", "get")
        .mockReturnValue("Win32");
      let checks = 0;
      vi.mocked(request).mockImplementation(async (path) => {
        if (path.endsWith("/status")) {
          if (++checks <= 3) {
            if (reason === "offline") throw new Error("offline");
            return { native: false, calculator: true };
          }
          return { native: true };
        }
        if (path.endsWith("/catalog")) return { scenarios: [] };
        return [];
      });
      try {
        render(
          <MemoryRouter initialEntries={["/tax-desk"]}>
            <TaxDesk />
          </MemoryRouter>,
        );
        expect(
          await screen.findByText(message, {}, { timeout: 8000 }),
        ).toBeVisible();
        expect(screen.queryByTestId("advisor-surface")).toBeNull();
        expect(screen.queryByText("taxDesk.reports")).toBeNull();
        expect(screen.getByText("taxDesk.connected")).toBeVisible();
        click("retry");
        expect(await screen.findByTestId("advisor-surface")).toBeVisible();
        expect(screen.queryByText(message)).toBeNull();
        expect(checks).toBe(4);
        // No injected host key means no mount or authorization request.
        expect(
          vi
            .mocked(request)
            .mock.calls.some(([path]) => path.includes("/embedded")),
        ).toBe(false);
      } finally {
        platform.mockRestore();
        vi.unstubAllGlobals();
      }
    },
    20000,
  );
  it("preserves the customer's report view when native support returns", async () => {
    vi.stubGlobal("_wails", { invoke: vi.fn() });
    let checks = 0;
    vi.mocked(request).mockImplementation(async (path) => {
      if (path.endsWith("/status")) return { native: ++checks > 1 };
      if (path === "/customers") return [{ id: "c1", name: "Example" }];
      return [];
    });
    try {
      render(
        <MemoryRouter initialEntries={["/tax-desk?tab=reports&customer=c1"]}>
          <TaxDesk />
        </MemoryRouter>,
      );
      expect(await screen.findByText("taxDesk.nativeFallback")).toBeVisible();
      expect(await screen.findByText("taxDesk.noReports")).toBeVisible();
      click("retry");
      expect(
        await screen.findByRole("button", { name: "taxDesk.connected" }),
      ).toHaveAttribute("aria-pressed", "true");
      expect(
        screen.getByRole("button", { name: "taxDesk.reports" }),
      ).toHaveAttribute("aria-current", "page");
      expect(screen.queryByTestId("advisor-surface")).toBeNull();
      const paths = vi.mocked(request).mock.calls.map(([path]) => path);
      expect(paths.filter((path) => path === "/customers")).toHaveLength(1);
      expect(
        paths.filter(
          (path) => path === "/tax-desk/advisor/reports?customer_id=c1",
        ),
      ).toHaveLength(1);
    } finally {
      vi.unstubAllGlobals();
    }
  }, 20000);
  it("mounts only in the desktop, reuses the surface and never launches a second app", async () => {
    vi.mocked(request).mockImplementation(async (path) => {
      if (path.endsWith("/status"))
        return { native: true, version: "2.0.0.1220" };
      if (path.endsWith("/embedded/cloud"))
        return {
          state: "connected",
          expires_at: Math.floor(Date.now() / 1000) + 600,
        };
      if (path.endsWith("/embedded")) return { ok: true, archive: "saved" };
      return [{ id: "private", name: "Private account" }];
    });
    vi.stubGlobal("_wails", { invoke: vi.fn() });
    vi.stubGlobal("__kxczAdvisorHostKey", "b".repeat(64));
    vi.stubGlobal(
      "ResizeObserver",
      class {
        observe() {}
        disconnect() {}
      },
    );
    const getRect = vi
      .spyOn(HTMLElement.prototype, "getBoundingClientRect")
      .mockReturnValue(new DOMRect(100, 44, 600, 400));
    const commands = () =>
      vi
        .mocked(request)
        .mock.calls.filter(([path]) => path.endsWith("/embedded"))
        .map(([, init]) => JSON.parse(String(init?.body)));
    try {
      const page = render(
        <MemoryRouter initialEntries={["/tax-desk"]}>
          <TaxDesk />
        </MemoryRouter>,
      );
      await waitFor(() => expect(commands()[0]?.op).toBe("mount"), {
        timeout: 5000,
      });
      expect(JSON.stringify(commands())).not.toContain("private");
      expect(await screen.findByText("taxDesk.cloud.connected")).toBeVisible();
      expect(screen.getByText("taxDesk.archiveState.saved")).toBeVisible();
      const cloud = vi
        .mocked(request)
        .mock.calls.filter(([url]) => url.endsWith("/embedded/cloud"));
      expect(cloud).toHaveLength(1);
      expect(JSON.parse(String(cloud[0][1]?.body))).toEqual({
        lease: commands()[0].lease,
      });
      click("connected");
      await waitFor(() => expect(commands().at(-1)?.op).toBe("hide"));
      click("original");
      await waitFor(() => expect(commands().at(-1)?.op).toBe("place"));
      page.unmount();
      await waitFor(() => expect(commands().at(-1)?.op).toBe("close"));
      expect(new Set(commands().map((c) => c.lease)).size).toBe(1);
      expect(
        vi.mocked(request).mock.calls.some(([url]) => url.endsWith("/open")),
      ).toBe(false);
    } finally {
      getRect.mockRestore();
      vi.unstubAllGlobals();
    }
  }, 20000);
  it("files the confirmed result under the selected customer without sharing report text", async () => {
    vi.mocked(request).mockImplementation(async (path) => {
      if (path.endsWith("/status")) return { native: true, calculator: true };
      if (path.endsWith("/catalog"))
        return {
          scenarios: [
            {
              id: "bonus",
              category: "Wages",
              title: "Bonus",
              fields: [
                {
                  id: "bonus",
                  label: "Bonus amount",
                  kind: "money",
                  minimum: 0,
                  maximum: 1000000,
                  hasDefault: true,
                  defaultValue: 60000,
                },
                {
                  id: "date",
                  label: "Tax date",
                  kind: "date",
                  minimum: 19000101,
                  maximum: 21001231,
                  hasDefault: true,
                  defaultValue: 20250515,
                },
                {
                  id: "region",
                  label: "Region",
                  kind: "choice",
                  options: ["A", "B"],
                  optionValues: [10, 20],
                  hasDefault: true,
                  defaultValue: 20,
                },
              ],
              recordColumns: [],
              recordLimit: 0,
            },
          ],
        };
      if (path.includes("/calculate"))
        return {
          title: "Bonus",
          rows: [{ label: "Total", value: 300, percent: false }],
          notes: [],
          detailText: "Private details",
          reportText: "Private report",
          summary: "Only the total",
        };
      if (path === "/agents") return [];
      return [{ id: "c1", name: "My Customer" }];
    });
    render(
      <MemoryRouter initialEntries={["/tax-desk?customer=c1"]}>
        <TaxDesk />
      </MemoryRouter>,
    );
    await screen.findByText("taxDesk.categories.salary");
    fireEvent.change(screen.getByLabelText("taxDesk.search"), {
      target: { value: "Bonus" },
    });
    fireEvent.click(screen.getByText("Bonus"));
    fireEvent.change(screen.getByLabelText(/taxDesk.unit/), {
      target: { value: "万元" },
    });
    expect(screen.getByLabelText(/Bonus amount/)).toHaveValue(6);
    expect(
      screen.getByRole("button", { name: "taxDesk.calculate" }),
    ).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox"));
    click("calculate");
    expect(await screen.findByText(/Private report/)).toBeVisible();
    const calls = () =>
      vi
        .mocked(request)
        .mock.calls.filter(([path]) => path.includes("/calculate"));
    expect(calls()).toHaveLength(1);
    expect(calls()[0][0]).toEqual("/tax-desk/advisor/calculate?customer_id=c1");
    expect(JSON.parse(String(calls()[0][1]?.body))).toEqual({
      scenarioId: "bonus",
      values: { bonus: 6, date: 20250515, region: 20 },
      unit: "万元",
      confirmed: true,
    });
    expect(await screen.findByText("taxDesk.saved")).toBeVisible();
    expect(calls()).toHaveLength(1);
    click("ask");
    const summary = await screen.findByLabelText("taxDesk.summary");
    expect((summary as HTMLTextAreaElement).value).not.toMatch(
      /Private|My Customer/,
    );
  }, 20000);
  it("files a sales-only report once after confirmation", async () => {
    vi.mocked(request).mockImplementation(async (path) => {
      if (path.endsWith("/status")) return { analysis: true };
      if (path.endsWith("/options"))
        return { industry: [{ label: "Retail", value: "retail" }] };
      return [{ id: "c1", name: "My Customer" }];
    });
    vi.mocked(requestUpload).mockResolvedValue({
      title: "Invoices",
      summary: "Totals",
      reportText: "Invoice totals",
    });
    render(
      <MemoryRouter initialEntries={["/tax-desk?tab=invoice&customer=c1"]}>
        <TaxDesk />
      </MemoryRouter>,
    );
    const file = new File(["test"], "sales.xlsx");
    fireEvent.change(await screen.findByLabelText("taxDesk.sales"), {
      target: { files: [file] },
    });
    fireEvent.mouseDown(screen.getByLabelText("taxDesk.industry"));
    fireEvent.click((await screen.findAllByText("Retail")).at(-1)!);
    click("analyze");
    await waitFor(() =>
      expect(screen.getAllByText("taxDesk.confirmFiles")).toHaveLength(2),
    );
    expect(requestUpload).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("checkbox"));
    click("analyze");
    expect(await screen.findByText("Invoice totals")).toBeVisible();
    const calls = vi.mocked(requestUpload).mock.calls;
    expect(calls[0][0]).toBe("/tax-desk/advisor/analyze");
    expect(Object.fromEntries(calls[0][1])).toEqual({
      second: file,
      module: "invoice",
      customer_id: "c1",
      industry: "retail",
      confirmed: "true",
    });
    await screen.findByText("taxDesk.saved");
    expect(calls).toHaveLength(1);
    expect(calls[0][1].get("first")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "taxDesk.remove" }));
    expect(screen.queryByText("Invoice totals")).toBeNull();
    expect(screen.getByRole("checkbox")).not.toBeChecked();
  }, 20000);
  it("combines the advisor archive with the original reports, filtered by customer", async () => {
    vi.mocked(request).mockImplementation(async (path) => {
      if (path.includes("/advisor/reports"))
        return [
          {
            id: "r1",
            kind: "invoice",
            customer_id: "c1",
            name: "Example",
            created_at: 1770000000,
            period: "2026",
            title: "Invoices",
            summary: "Totals",
            reportText: "Details",
          },
        ];
      if (path === "/customers") return [{ id: "c1", name: "Example" }];
      return [];
    });
    render(
      <MemoryRouter initialEntries={["/tax-desk?tab=reports&customer=c1"]}>
        <TaxDesk />
      </MemoryRouter>,
    );
    expect(await screen.findByText(/Invoices/)).toBeVisible();
    expect(vi.mocked(request).mock.calls.map(([path]) => path)).toEqual(
      expect.arrayContaining([
        "/tax-desk/advisor/reports?customer_id=c1",
        "/tax-desk/reports?customer_id=c1",
      ]),
    );
  }, 20000);
  it("keeps ambiguous reports out of client files until a customer is confirmed", async () => {
    let assigned = false;
    vi.mocked(request).mockImplementation(async (path, opts) => {
      if (path === "/customers")
        return [{ id: "c1", name: "Archive Co", tax_id: "A7" }];
      if (path.endsWith("/advisor/pending"))
        return assigned
          ? []
          : [
              {
                id: "p1",
                kind: "invoice",
                company: "Archive",
                title: "VAT report",
                filename: "VAT.docx",
                pending_reason: "ambiguous",
                name: "",
                customer_id: "",
              },
            ];
      if (path === "/customer-archive/items/p1/associations") {
        expect(JSON.parse(String(opts?.body))).toEqual({
          associations: [{ customer_id: "c1", excerpt: "" }],
        });
        assigned = true;
      }
      return [];
    });
    render(
      <MemoryRouter initialEntries={["/tax-desk?tab=reports"]}>
        <TaxDesk />
      </MemoryRouter>,
    );
    expect(
      await screen.findByText("taxDesk.pendingReason.ambiguous"),
    ).toBeVisible();
    expect(
      screen.getByRole("button", { name: "taxDesk.confirmNative" }),
    ).toBeDisabled();
    fireEvent.mouseDown(
      screen.getByRole("combobox", { name: "taxDesk.nativeCustomer" }),
    );
    fireEvent.click((await screen.findAllByText("Archive Co · A7")).at(-1)!);
    click("confirmNative");
    await waitFor(
      () =>
        expect(
          screen.queryByText("taxDesk.pendingReason.ambiguous"),
        ).toBeNull(),
      { timeout: 5000 },
    );
    expect(assigned).toBe(true);
  }, 20000);
  it("redirects former opportunity links without loading private customer data", async () => {
    render(
      <MemoryRouter
        initialEntries={["/tax-desk?tab=opportunities&customer=private"]}
      >
        <Routes>
          <Route path="/tax-desk" element={<TaxDesk />} />
          <Route path="/experts" element={<div>Experts</div>} />
        </Routes>
      </MemoryRouter>,
    );
    expect(await screen.findByText("Experts")).toBeVisible();
    expect(request).not.toHaveBeenCalled();
  });
});
