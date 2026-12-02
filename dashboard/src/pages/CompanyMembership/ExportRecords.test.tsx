import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import ExportRecords from "./ExportRecords";
import { companyMembershipApi } from "../../api/modules/companyMembership";
vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t }) };
});
vi.mock("../../utils/desktopChrome", () => ({ isDesktopShell: () => true }));
vi.mock("../../api/modules/companyMembership", () => ({
  companyMembershipApi: {
    savePersonalRecords: vi.fn(),
    exportPersonalRecords: vi.fn(),
  },
}));
beforeEach(() => vi.clearAllMocks());
it("uses the dedicated desktop save endpoint and reports the resulting path", async () => {
  vi.mocked(companyMembershipApi.savePersonalRecords).mockResolvedValue({
    path: "C:/Users/test/Downloads/personal.zip",
    filename: "personal.zip",
  });
  render(<ExportRecords />);
  expect(companyMembershipApi.savePersonalRecords).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("button", { name: "companyMembership.exportRecords" }),
  );
  await screen.findByText("C:/Users/test/Downloads/personal.zip");
  expect(companyMembershipApi.savePersonalRecords).toHaveBeenCalledTimes(1);
  expect(companyMembershipApi.exportPersonalRecords).not.toHaveBeenCalled();
});
it("keeps export retryable after failure without claiming success", async () => {
  vi.mocked(companyMembershipApi.savePersonalRecords).mockRejectedValue(
    new Error("read failed"),
  );
  render(<ExportRecords />);
  const button = screen.getByRole("button", {
    name: "companyMembership.exportRecords",
  });
  fireEvent.click(button);
  await screen.findByRole("alert");
  await waitFor(() => expect(button).toBeEnabled());
  expect(
    screen.queryByText("companyMembership.exportSaved"),
  ).not.toBeInTheDocument();
});
