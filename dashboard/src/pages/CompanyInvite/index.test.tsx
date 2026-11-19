import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { authApi } from "../../api/modules/auth";
import { companyMembershipApi } from "../../api/modules/companyMembership";
import CompanyInvitePage from ".";
vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t }) };
});
vi.mock("../../components/ProductBrand", () => ({ default: () => null }));
vi.mock("../../api/modules/auth", () => ({
  authApi: { getAuthStatus: vi.fn() },
}));
vi.mock("../../api/modules/companyMembership", () => ({
  companyMembershipApi: { preview: vi.fn() },
}));
const token = "a".repeat(43);
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(authApi.getAuthStatus).mockResolvedValue({
    enabled: true,
    has_password: true,
    setup_required: false,
    company_auth_mode: "authority",
  });
  vi.mocked(companyMembershipApi.preview).mockResolvedValue({
    identity_origin: "personal",
    requested_username: null,
    customer_name: "Target customer",
    owner_username: "owner-qa",
    software_expires_at: 2000000000,
    invitation_expires_at: 1900000000,
  });
  window.history.replaceState({}, "", `/company-invite#token=${token}`);
});
it("removes the fragment and requires explicit preview without consuming an invitation", async () => {
  render(
    <MemoryRouter>
      <CompanyInvitePage />
    </MemoryRouter>,
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", {
        name: "companyMembership.previewInvitation",
      }),
    ).toBeEnabled(),
  );
  expect(window.location.hash).toBe("");
  expect(companyMembershipApi.preview).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("button", { name: "companyMembership.previewInvitation" }),
  );
  await screen.findByText("Target customer");
  expect(companyMembershipApi.preview).toHaveBeenCalledExactlyOnceWith(
    token,
    false,
  );
  expect(
    screen.getByText("companyMembership.installJoinNext"),
  ).toBeInTheDocument();
  const download = screen.getByRole("button", {
    name: "companyMembership.downloadWindows64",
  });
  const form = download.closest("form")!;
  expect(form).toHaveAttribute("method", "post");
  expect(form).toHaveAttribute("target", "_self");
  expect(form).toHaveAttribute(
    "action",
    "/api/company-auth/invitation/installer",
  );
  expect(form.getAttribute("action")).not.toContain(token);
  expect(form.querySelector('input[name="token"]')).toHaveValue(token);
  expect(download).toHaveAttribute("name", "platform");
  expect(download).toHaveAttribute("value", "windows-amd64");
  expect(
    screen.getByRole("button", {
      name: "companyMembership.downloadWindowsArm",
    }),
  ).toHaveAttribute("value", "windows-arm64");
});
