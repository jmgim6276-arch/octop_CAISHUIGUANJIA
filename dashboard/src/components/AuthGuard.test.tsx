import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router-dom";
import { useEffect } from "react";
import AuthGuard from "./AuthGuard";

vi.mock("../api/modules/auth", () => ({
  authApi: {
    getAuthStatus: vi.fn(),
    me: vi.fn(),
  },
}));

vi.mock("../api/request", () => ({
  getAuthToken: vi.fn(() => null),
  clearAuthToken: vi.fn(),
}));

vi.mock("../utils/locale", () => ({
  applyUserLocale: vi.fn(() => Promise.resolve()),
}));

import { authApi } from "../api/modules/auth";
import { getAuthToken } from "../api/request";

describe("AuthGuard offline boot", () => {
  beforeEach(() => {
    vi.mocked(authApi.getAuthStatus).mockReset();
    vi.mocked(authApi.me).mockReset();
    vi.mocked(getAuthToken).mockReset();
    vi.mocked(getAuthToken).mockReturnValue(null);
  });

  it("keeps a licensed client out of the shell when online verification is unavailable", async () => {
    vi.mocked(getAuthToken).mockReturnValue("company-bound-token");
    vi.mocked(authApi.getAuthStatus).mockResolvedValue({
      setup_required: false,
      setup_done: true,
      enabled: true,
      has_password: true,
      wizard_password_exists: false,
      wizard_password_required: false,
      database_bound: true,
      company_auth_mode: "client",
    });
    vi.mocked(authApi.me).mockRejectedValue(
      new Error('HTTP 503 - {"error":{"code":"COMPANY_AUTH_UNAVAILABLE"}}'),
    );
    render(
      <MemoryRouter>
        <AuthGuard>
          <div>business-shell</div>
        </AuthGuard>
      </MemoryRouter>,
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /companyAccounts.onlineRequired|联网/,
    );
    expect(screen.queryByText("business-shell")).not.toBeInTheDocument();
  });

  it("redirects authority users before mounting the business shell", async () => {
    vi.mocked(getAuthToken).mockReturnValue("portal-token");
    vi.mocked(authApi.getAuthStatus).mockResolvedValue({
      setup_required: false,
      setup_done: true,
      enabled: true,
      has_password: true,
      wizard_password_exists: false,
      wizard_password_required: false,
      database_bound: true,
      company_auth_mode: "authority",
    });
    vi.mocked(authApi.me).mockResolvedValue({
      id: 1,
      username: "operator",
      display_name: null,
      role: "admin",
      locale: "zh",
      company_auth_mode: "authority",
    });
    const businessMount = vi.fn();
    function Business() {
      businessMount();
      return <div>business-shell</div>;
    }
    render(
      <MemoryRouter initialEntries={["/chat"]}>
        <Routes>
          <Route
            path="/chat"
            element={
              <AuthGuard>
                <Business />
              </AuthGuard>
            }
          />
          <Route
            path="/company-accounts"
            element={<div>company-console</div>}
          />
        </Routes>
      </MemoryRouter>,
    );
    expect(await screen.findByText("company-console")).toBeInTheDocument();
    expect(businessMount).not.toHaveBeenCalled();
  });

  it.each(["/chat", "/experts", "/admin/models"])(
    "sends restricted users from %s to self service without mounting business content",
    async (path) => {
      vi.mocked(getAuthToken).mockReturnValue("restricted-session");
      vi.mocked(authApi.getAuthStatus).mockResolvedValue({
        setup_required: false,
        setup_done: true,
        enabled: true,
        has_password: true,
        wizard_password_exists: false,
        wizard_password_required: false,
        database_bound: true,
        company_auth_mode: "client",
      });
      vi.mocked(authApi.me).mockResolvedValue({
        id: 2,
        username: "expired",
        display_name: null,
        role: "user",
        locale: "zh",
        company_auth_mode: "client",
        company_account: {
          access: "restricted",
          account_name: "Expired customer",
          expires_at: 1,
          kind: "owner",
        },
      });
      const businessMount = vi.fn();
      function Business() {
        businessMount();
        return <div>business-content</div>;
      }
      render(
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route
              path={path}
              element={
                <AuthGuard>
                  <Business />
                </AuthGuard>
              }
            />
            <Route
              path="/company-membership"
              element={
                <AuthGuard key="membership">
                  <div>limited-self-service</div>
                </AuthGuard>
              }
            />
          </Routes>
        </MemoryRouter>,
      );
      expect(
        await screen.findByText("limited-self-service"),
      ).toBeInTheDocument();
      expect(businessMount).not.toHaveBeenCalled();
    },
  );

  it("shows offline panel instead of the protected shell when setup/status fails", async () => {
    vi.mocked(authApi.getAuthStatus).mockRejectedValue(
      new TypeError("Failed to fetch"),
    );

    render(
      <MemoryRouter>
        <AuthGuard>
          <div>protected-shell</div>
        </AuthGuard>
      </MemoryRouter>,
    );

    const alert = await screen.findByRole("alert");
    expect(alert).toBeInTheDocument();
    expect(alert.textContent).toMatch(
      /errors\.offlineTitle|Cannot reach|无法连接/,
    );
    expect(
      screen.getByRole("button", { name: /errors\.retry|Retry|重试/ }),
    ).toBeInTheDocument();
    expect(screen.queryByText("protected-shell")).not.toBeInTheDocument();
  });

  it("keeps the authenticated shell mounted across in-app navigations", async () => {
    vi.mocked(getAuthToken).mockReturnValue("tok");
    vi.mocked(authApi.getAuthStatus).mockResolvedValue({
      setup_required: false,
      has_admin: true,
    } as never);
    vi.mocked(authApi.me).mockResolvedValue({
      user_id: 1,
      username: "admin",
      role: "admin",
      locale: "zh",
    } as never);

    function NavProbe() {
      const navigate = useNavigate();
      useEffect(() => {
        navigate("/b");
      }, [navigate]);
      return <div>protected-shell</div>;
    }

    render(
      <MemoryRouter initialEntries={["/a"]}>
        <AuthGuard>
          <Routes>
            <Route path="/a" element={<NavProbe />} />
            <Route path="/b" element={<div>protected-shell</div>} />
          </Routes>
        </AuthGuard>
      </MemoryRouter>,
    );

    expect(await screen.findByText("protected-shell")).toBeInTheDocument();
    await waitFor(() => {
      expect(authApi.getAuthStatus).toHaveBeenCalledTimes(1);
    });
    // Give route-driven navigate identity churn a tick; gate must not re-run.
    await waitFor(() => {
      expect(screen.getByText("protected-shell")).toBeInTheDocument();
    });
    expect(authApi.getAuthStatus).toHaveBeenCalledTimes(1);
    expect(authApi.me).toHaveBeenCalledTimes(1);
  });

  it("retries auth from the offline panel without leaving a blank shell", async () => {
    vi.mocked(authApi.getAuthStatus)
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValue({
        setup_required: false,
        has_admin: true,
      } as never);
    vi.mocked(getAuthToken).mockReturnValue("tok");
    vi.mocked(authApi.me).mockResolvedValue({
      user_id: 1,
      username: "admin",
      role: "admin",
      locale: "zh",
    } as never);

    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <AuthGuard>
          <div>protected-shell</div>
        </AuthGuard>
      </MemoryRouter>,
    );

    const retry = await screen.findByRole("button", {
      name: /errors\.retry|Retry|重试/,
    });
    await user.click(retry);
    expect(await screen.findByText("protected-shell")).toBeInTheDocument();
  });
});
