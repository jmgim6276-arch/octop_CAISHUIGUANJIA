import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import KeyRemark from "./KeyRemark";
const api = vi.hoisted(() => ({
  keyRemark: vi.fn(),
  confirmKeyRemark: vi.fn(),
  copy: vi.fn(),
  t: (key: string) => key,
}));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: api.t }) }));
vi.mock("../../api/modules/companyModels", () => ({ companyModelsApi: api }));
vi.mock("../../utils/copyText", () => ({ copyText: api.copy }));
it("copying does not confirm cloud synchronization and confirmation uses the displayed snapshot", async () => {
  const snapshot = {
    account_id: "customer",
    binding_id: "binding-1",
    customer_name: "Company",
    owner_username: "owner",
  };
  api.keyRemark.mockResolvedValue({
    ...snapshot,
    suggested_remark: "Company / owner / customer",
    confirmed: false,
  });
  api.copy.mockResolvedValue(true);
  api.confirmKeyRemark.mockImplementation(async () => {
    api.keyRemark.mockResolvedValue({
      ...snapshot,
      suggested_remark: "Company / owner / customer",
      confirmed: true,
    });
  });
  render(<KeyRemark keyId="key" />);
  fireEvent.click(
    await screen.findByRole("button", { name: "companyModels.remarkCopy" }),
  );
  await waitFor(() =>
    expect(api.copy).toHaveBeenCalledWith("Company / owner / customer"),
  );
  expect(api.confirmKeyRemark).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("button", { name: "companyModels.remarkConfirm" }),
  );
  fireEvent.click(await screen.findByRole("button", { name: "OK" }));
  await waitFor(() =>
    expect(api.confirmKeyRemark).toHaveBeenCalledWith("key", snapshot),
  );
  expect(
    await screen.findByText("companyModels.remarkConfirmed"),
  ).toBeInTheDocument();
});
