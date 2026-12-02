import { fireEvent, render, screen } from "@testing-library/react";
import { it, expect, vi } from "vitest";
import CompanyContentPanel from ".";
import { companyContentApi as api } from "../../api/modules/companyContent";

vi.mock("../../api/modules/companyContent", () => ({
  companyContentApi: { overview: vi.fn() },
}));
vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t }) };
});

it("uses loading recovery copy for both refresh and retry failures", async () => {
  vi.mocked(api.overview)
    .mockResolvedValueOnce({
      sequence: 0,
      channels: { stable: null },
      drafts: [],
      releases: [],
      receipts: [],
    })
    .mockRejectedValue(new Error("Request failed: 500 Internal Server Error"));
  render(<CompanyContentPanel onDirty={vi.fn()} />);
  await screen.findByText("companyContent.noDrafts");
  fireEvent.click(
    screen.getByRole("button", { name: "companyContent.refresh" }),
  );
  expect(
    await screen.findByText("companyContent.loadFailed"),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "companyContent.retry" }));
  expect(
    await screen.findByText("companyContent.loadFailed"),
  ).toBeInTheDocument();
  expect(
    screen.queryByText("companyContent.saveFailed"),
  ).not.toBeInTheDocument();
});
