import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import {
  companyAccountsApi,
  type CompanyAccount,
  type CompanyMember,
} from "../../api/modules/companyAccounts";
import OriginVerification from "./OriginVerification";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));
vi.mock("../../api/modules/companyAccounts", () => ({
  companyAccountsApi: { verifyOrigin: vi.fn() },
}));
const member: CompanyMember = {
  member_id: "legacy",
  user_id: 3,
  username: "legacy-user",
  display_name: null,
  kind: "owner",
  enabled: 1,
  seat: null,
  origin: "unknown",
};
const account: CompanyAccount = {
  account_id: "customer",
  name: "Customer",
  contact: "",
  enabled: 1,
  expires_at: 2000000000,
  active: true,
  seat_count: 1,
  members: [member],
  license_type: "licensed",
  trial_expires_at: null,
  activated_at: null,
};
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(companyAccountsApi.verifyOrigin).mockReset();
});

async function fill() {
  fireEvent.mouseDown(screen.getByRole("combobox"));
  fireEvent.click(await screen.findByText("companyMembership.origin_personal"));
  fireEvent.change(
    screen.getByLabelText("companyMembership.verificationEvidence"),
    {
      target: {
        value:
          "  Verified original customer registration and ownership records.  ",
      },
    },
  );
}

it("requires explicit consent and keeps the evidence after a rejected verification", async () => {
  vi.mocked(companyAccountsApi.verifyOrigin).mockRejectedValue(
    new Error("conflict"),
  );
  const saved = vi.fn();
  render(
    <OriginVerification
      account={account}
      member={member}
      onClose={vi.fn()}
      onSaved={saved}
    />,
  );
  await fill();
  fireEvent.click(screen.getByRole("button", { name: "OK" }));
  await screen.findByText("companyMembership.acceptRequired");
  expect(companyAccountsApi.verifyOrigin).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(screen.getByRole("button", { name: "OK" }));
  await waitFor(() =>
    expect(companyAccountsApi.verifyOrigin).toHaveBeenCalledExactlyOnceWith(
      "customer",
      "legacy",
      "personal",
      "Verified original customer registration and ownership records.",
    ),
  );
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "OK" })).toBeEnabled(),
  );
  expect(
    screen.getByLabelText("companyMembership.verificationEvidence"),
  ).toHaveValue(
    "  Verified original customer registration and ownership records.  ",
  );
  expect(saved).not.toHaveBeenCalled();
});

it("prevents duplicate submissions while verification is pending", async () => {
  let finish!: () => void;
  vi.mocked(companyAccountsApi.verifyOrigin).mockImplementation(
    () =>
      new Promise<void>((resolve) => {
        finish = resolve;
      }),
  );
  const saved = vi.fn().mockResolvedValue(undefined);
  render(
    <OriginVerification
      account={account}
      member={member}
      onClose={vi.fn()}
      onSaved={saved}
    />,
  );
  await fill();
  fireEvent.click(screen.getByRole("checkbox"));
  const submit = screen.getByRole("button", { name: "OK" });
  fireEvent.click(submit);
  await waitFor(() =>
    expect(companyAccountsApi.verifyOrigin).toHaveBeenCalledTimes(1),
  );
  fireEvent.click(submit);
  expect(companyAccountsApi.verifyOrigin).toHaveBeenCalledTimes(1);
  finish();
  await waitFor(() => expect(saved).toHaveBeenCalledTimes(1));
});
