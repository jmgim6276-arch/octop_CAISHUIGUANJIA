import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import CompanyUsers from "./CompanyUsers";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));
vi.mock("./CompanyMembers", () => ({
  default: ({ embedded }: { embedded: boolean }) => (
    <div>{embedded ? "company-members" : "unexpected-shell"}</div>
  ),
}));

it("keeps company membership management and marks unintegrated providers unavailable", () => {
  render(<CompanyUsers />);
  expect(screen.getByText("company-members")).toBeInTheDocument();
  fireEvent.click(
    screen.getByRole("tab", { name: "companyMembers.loginMethods" }),
  );
  expect(screen.queryByText("company-members")).not.toBeInTheDocument();
  expect(screen.getAllByText("companyMembers.loginPending")).toHaveLength(5);
  expect(screen.getAllByText("companyMembers.loginAvailable")).toHaveLength(1);
  expect(
    screen.getByText("companyMembers.loginStagedHint"),
  ).toBeInTheDocument();
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "adminUsers.tabLocal" }));
  expect(screen.getByText("company-members")).toBeInTheDocument();
});
