import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { request } from "../../api/request";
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
  beforeEach(() => vi.mocked(request).mockReset());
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
  it("only offers annual planning and reports", async () => {
    vi.mocked(request).mockResolvedValue([]);
    render(
      <MemoryRouter initialEntries={["/tax-desk"]}>
        <TaxDesk />
      </MemoryRouter>,
    );
    expect(
      (await screen.findAllByRole("tab")).map((el) => el.textContent),
    ).toEqual(["taxDesk.annual", "taxDesk.reports"]);
    fireEvent.click(screen.getByRole("tab", { name: "taxDesk.reports" }));
    expect(await screen.findByText("taxDesk.noReports")).toBeVisible();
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
