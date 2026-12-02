import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { authApi } from "../../api/modules/auth";
import { companyMembershipApi } from "../../api/modules/companyMembership";
import PhoneBinding from "./PhoneBinding";
vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t }) };
});
vi.mock("../../api/modules/auth", () => ({
  authApi: { getRegistration: vi.fn(), sendPhoneCode: vi.fn() },
}));
vi.mock("../../api/modules/companyMembership", () => ({
  companyMembershipApi: { bindPhone: vi.fn() },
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
  vi.mocked(companyMembershipApi.bindPhone).mockResolvedValue({
    state: "updated",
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
    expect(
      screen.getByRole("button", { name: "companyMembership.verifyBindPhone" }),
    ).toBeEnabled(),
  );
}
it("binds verified phone and retries profile refresh without submitting a consumed proof twice", async () => {
  const onBound = vi
    .fn()
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValue(undefined);
  render(<PhoneBinding onBound={onBound} />);
  await sendCode();
  fireEvent.change(screen.getByLabelText("companyMembership.smsCode"), {
    target: { value: "123456" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "companyMembership.verifyBindPhone" }),
  );
  await screen.findByText("companyMembership.phoneBound");
  expect(companyMembershipApi.bindPhone).toHaveBeenCalledExactlyOnceWith(
    "13800000003",
    "qa-proof",
    "123456",
  );
  const refresh = await screen.findByRole("button", {
    name: "companyAccounts.refresh",
  });
  await waitFor(() => expect(refresh).toBeEnabled());
  fireEvent.click(refresh);
  await waitFor(() => expect(onBound).toHaveBeenCalledTimes(2));
  expect(companyMembershipApi.bindPhone).toHaveBeenCalledTimes(1);
});
it("discards the challenge when the phone changes", async () => {
  render(<PhoneBinding onBound={vi.fn()} />);
  await sendCode();
  fireEvent.change(screen.getByLabelText("companyMembership.phone"), {
    target: { value: "13800000004" },
  });
  expect(
    screen.getByRole("button", { name: "companyMembership.verifyBindPhone" }),
  ).toBeDisabled();
  expect(companyMembershipApi.bindPhone).not.toHaveBeenCalled();
});
