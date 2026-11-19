import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import PendingInvitation from "./PendingInvitation";
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));
it("requires renewed consent to resume and explicit confirmation to cancel", async () => {
  const resume = vi.fn();
  const cancel = vi.fn();
  render(
    <PendingInvitation
      invitation={{
        invite_id: "invite",
        accepted_at: 1,
        target_account_id: "target",
        customer_name: "Customer",
      }}
      busy={false}
      onResume={resume}
      onCancel={cancel}
    />,
  );
  const button = screen.getByRole("button", {
    name: "companyMembership.resumeInvitation",
  });
  expect(button).toBeDisabled();
  fireEvent.click(
    screen.getByRole("checkbox", { name: "companyMembership.resumeConsent" }),
  );
  fireEvent.click(button);
  expect(resume).toHaveBeenCalledWith(true, false);
  fireEvent.click(
    screen.getByRole("button", { name: "companyMembership.cancelInvitation" }),
  );
  expect(cancel).not.toHaveBeenCalled();
  fireEvent.click(await screen.findByRole("button", { name: "OK" }));
  expect(cancel).toHaveBeenCalledOnce();
});
