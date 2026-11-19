import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { authApi } from "../../api/modules/auth";
import { companyMembershipApi } from "../../api/modules/companyMembership";
import CompanyPasswordReset from "./CompanyPasswordReset";
import { clearAuthToken } from "../../api/request";
vi.mock("../../api/request", () => ({ clearAuthToken: vi.fn() }));
vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t }) };
});
vi.mock("../../api/modules/auth", () => ({
  authApi: { getRegistration: vi.fn(), sendPhoneCode: vi.fn() },
}));
vi.mock("../../api/modules/companyMembership", () => ({
  companyMembershipApi: { resetOwnPassword: vi.fn() },
}));
vi.mock("./CaptchaField", async () => {
  const React = await import("react");
  return {
    default: React.forwardRef(function MockCaptcha(
      props: { onReadyChange: (value: boolean) => void; resetKey: number },
      ref,
    ) {
      React.useImperativeHandle(ref, () => ({
        getToken: async () => "qa-captcha",
      }));
      const { onReadyChange, resetKey } = props;
      React.useEffect(() => {
        onReadyChange(true);
      }, [onReadyChange, resetKey]);
      return null;
    }),
  };
});
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(authApi.getRegistration).mockResolvedValue({
    trial_hours: 24,
    captcha: { provider: "none" },
    phone_required: true,
    sms_available: true,
  });
  vi.mocked(authApi.sendPhoneCode).mockResolvedValue({
    challenge_id: "qa-proof",
    expires_in: 300,
    retry_after: 60,
  });
  vi.mocked(companyMembershipApi.resetOwnPassword).mockResolvedValue(undefined);
});
async function sendCode() {
  fireEvent.change(screen.getByLabelText("companyMembership.phone"), {
    target: { value: "13800000003" },
  });
  const send = screen.getByRole("button", { name: "companyAccounts.sendSms" });
  await waitFor(() => expect(send).toBeEnabled());
  fireEvent.click(send);
  await waitFor(() =>
    expect(
      screen.getByRole("button", {
        name: "companyMembership.resetOwnPassword",
      }),
    ).toBeEnabled(),
  );
}

it("verifies own phone and matching passwords, then clears the old session", async () => {
  render(<CompanyPasswordReset />);
  await sendCode();
  fireEvent.change(screen.getByLabelText("login.username"), {
    target: { value: "member" },
  });
  fireEvent.change(screen.getByLabelText("companyMembership.smsCode"), {
    target: { value: "123456" },
  });
  fireEvent.change(
    screen.getByLabelText("companyMembership.resetNewPassword"),
    { target: { value: "NewSecret947!" } },
  );
  fireEvent.change(
    screen.getByLabelText("companyMembership.resetConfirmPassword"),
    { target: { value: "different" } },
  );
  fireEvent.click(
    screen.getByRole("button", { name: "companyMembership.resetOwnPassword" }),
  );
  expect(
    await screen.findByText("companyMembership.resetPasswordMismatch"),
  ).toBeInTheDocument();
  expect(companyMembershipApi.resetOwnPassword).not.toHaveBeenCalled();
  fireEvent.change(
    screen.getByLabelText("companyMembership.resetConfirmPassword"),
    { target: { value: "NewSecret947!" } },
  );
  fireEvent.click(
    screen.getByRole("button", { name: "companyMembership.resetOwnPassword" }),
  );
  expect(
    await screen.findByText("companyMembership.passwordResetDone"),
  ).toBeInTheDocument();
  expect(companyMembershipApi.resetOwnPassword).toHaveBeenCalledExactlyOnceWith(
    {
      username: "member",
      phone: "13800000003",
      challenge_id: "qa-proof",
      sms_code: "123456",
      new_password: "NewSecret947!",
    },
  );
  expect(clearAuthToken).toHaveBeenCalledOnce();
  expect(
    screen.queryByLabelText("companyMembership.resetNewPassword"),
  ).not.toBeInTheDocument();
});
it("invalidates phone proof when its phone changes", async () => {
  render(<CompanyPasswordReset />);
  await sendCode();
  fireEvent.change(screen.getByLabelText("companyMembership.phone"), {
    target: { value: "13800000004" },
  });
  expect(
    screen.getByRole("button", { name: "companyMembership.resetOwnPassword" }),
  ).toBeDisabled();
});
