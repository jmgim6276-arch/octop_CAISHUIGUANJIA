import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { authApi } from "../../api/modules/auth";
import { companyMembershipApi } from "../../api/modules/companyMembership";
import InvitationActivation from "./Activation";
vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t }) };
});
vi.mock("../../api/modules/auth", () => ({
  authApi: { getRegistration: vi.fn(), sendPhoneCode: vi.fn() },
}));
vi.mock("../../api/modules/companyMembership", () => ({
  companyMembershipApi: { registerInvitation: vi.fn() },
}));
vi.mock("../Login/CaptchaField", async () => {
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
  vi.mocked(companyMembershipApi.registerInvitation).mockResolvedValue({
    username: "assigned",
    user_id: 10,
  });
});
async function sendCode() {
  fireEvent.change(screen.getByLabelText("companyMembership.phone"), {
    target: { value: "13800000003" },
  });
  const send = screen.getByRole("button", { name: "companyAccounts.sendSms" });
  await waitFor(() => expect(send).toBeEnabled());
  fireEvent.click(send);
  await waitFor(() =>
    expect(authApi.sendPhoneCode).toHaveBeenCalledWith({
      phone: "13800000003",
      captcha_token: "qa-captcha",
    }),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "companyMembership.activateJoin" }),
    ).toBeEnabled(),
  );
}
it("activates only with assigned username, phone proof, own password and explicit consent", async () => {
  render(
    <InvitationActivation token="opaque-invite" client username="assigned" />,
  );
  expect(
    screen.getByLabelText("companyMembership.activationUsername"),
  ).toHaveAttribute("readonly");
  await sendCode();
  fireEvent.change(screen.getByLabelText("companyMembership.smsCode"), {
    target: { value: "123456" },
  });
  fireEvent.change(screen.getByLabelText("companyMembership.choosePassword"), {
    target: { value: "PersonalSecure617!" },
  });
  fireEvent.change(screen.getByLabelText("companyMembership.confirmPassword"), {
    target: { value: "PersonalSecure617!" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "companyMembership.activateJoin" }),
  );
  await screen.findByText("companyMembership.acceptRequired");
  expect(companyMembershipApi.registerInvitation).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("checkbox", {
      name: "companyMembership.activationConsent",
    }),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "companyMembership.activateJoin" }),
  );
  await screen.findByText("companyMembership.activationDone");
  expect(
    companyMembershipApi.registerInvitation,
  ).toHaveBeenCalledExactlyOnceWith(
    {
      token: "opaque-invite",
      username: "assigned",
      password: "PersonalSecure617!",
      phone: "13800000003",
      challenge_id: "qa-proof",
      sms_code: "123456",
    },
    true,
  );
  expect(document.querySelector('input[type="password"]')).toBeNull();
});
it("invalidates the previous phone proof when the phone changes", async () => {
  render(<InvitationActivation token="opaque-invite" client username={null} />);
  await sendCode();
  fireEvent.change(screen.getByLabelText("companyMembership.phone"), {
    target: { value: "13800000004" },
  });
  expect(
    screen.getByRole("button", { name: "companyMembership.activateJoin" }),
  ).toBeDisabled();
  expect(companyMembershipApi.registerInvitation).not.toHaveBeenCalled();
});
