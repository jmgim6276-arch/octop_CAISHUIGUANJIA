import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { expect, it, vi } from "vitest";
import CompanyModelTrafficButton from "./CompanyModelTrafficButton";

const traffic = vi.hoisted(() => vi.fn());
vi.mock("../../../../api/modules/companyModels", () => ({
  companyModelsApi: { traffic },
}));
vi.mock("../../../../hooks/useServerTimezone", () => ({
  useServerTimezone: () => "Asia/Shanghai",
}));

it("loads local counters only on request and hides stale or missing counts", async () => {
  traffic
    .mockResolvedValueOnce({
      company_model_waiting: 0,
      company_model_queued_total: 11,
      company_model_queue_rejected_total: 2,
      company_model_429_total: 17,
      company_model_stream_throttles_total: 5,
      company_model_retries_total: 10,
      company_model_recovered_total: 9,
      company_model_switches_total: 4,
    })
    .mockResolvedValueOnce({ messages_total: 1 })
    .mockRejectedValueOnce(new Error("sensitive error details"));
  render(<CompanyModelTrafficButton />);
  expect(traffic).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("button", { name: "companyModels.traffic.view" }),
  );
  const dialog = within(await screen.findByRole("dialog"));
  await waitFor(() => expect(dialog.getByText("17")).toBeVisible());
  expect(dialog.getByText("0")).toBeVisible();
  expect(dialog.getByText("4")).toBeVisible();
  expect(dialog.getByText("companyModels.traffic.switches")).toBeVisible();
  expect(dialog.getByText("companyModels.traffic.scope")).toBeVisible();
  const refresh = () =>
    fireEvent.click(dialog.getByRole("button", { name: "common.refresh" }));
  refresh();
  expect(
    await dialog.findByText("companyModels.traffic.unavailable"),
  ).toBeVisible();
  expect(dialog.queryByText("17")).toBeNull();
  expect(dialog.queryByText("0")).toBeNull();
  refresh();
  expect(
    await dialog.findByText("companyModels.traffic.unavailable"),
  ).toBeVisible();
  expect(dialog.queryByText("sensitive error details")).toBeNull();
});
