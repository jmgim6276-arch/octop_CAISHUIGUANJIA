import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { request } from "../../api/request";
import { Annual } from "./Annual";
import { Opportunities } from "./Opportunity";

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
  it("keeps free-text fields and private client information out of the draft", async () => {
    const item = {
      company: "虚构甲公司",
      kind: "sales",
      title: "非标准产品名",
      reason: "内部依据",
      action: "限内部办理",
      status: "待核实",
      owner: "负责人甲",
      note: "客户备注",
      period: "2026-11",
      score: 65,
    };
    vi.mocked(request)
      .mockResolvedValueOnce({
        items: [
          { ...item, id: "a" },
          { ...item, id: "b", kind: "review", status: "待复核" },
        ],
        issues: [],
        checklist: [],
        scanned: 1,
      })
      .mockResolvedValueOnce([]);
    render(
      <MemoryRouter>
        <Opportunities cid="customer-1" />
      </MemoryRouter>,
    );
    await screen.findByText("客户备注");
    click("ask");
    expect(
      await screen.findByRole("textbox", { name: "taxDesk.summary" }),
    ).toHaveValue("taxDesk.salesPrompt\n待核实");
    expect(vi.mocked(request).mock.calls.map((c) => c[0])).toEqual([
      "/tax-desk/opportunities?customer_id=customer-1",
      "/agents",
    ]);
  }, 20000);
});
