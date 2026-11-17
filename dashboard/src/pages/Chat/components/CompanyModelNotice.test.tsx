import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import {
  companyModelsApi,
  type ClientModelStatus,
} from "../../../api/modules/companyModels";
import CompanyModelNotice from "./CompanyModelNotice";
vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, values?: Record<string, string>) =>
      key + (values?.model ? ":" + values.model : ""),
  }),
}));
vi.mock("../../../api/modules/companyModels", () => ({
  companyModelsApi: { clientStatus: vi.fn() },
}));
const status: ClientModelStatus = {
  status: "ready",
  configuration: {
    catalog: {
      version: "v2",
      default_model: "new",
      models: [
        {
          id: "old",
          name: "Old",
          enabled: false,
          replacement: "new",
          input: ["text"],
        },
        {
          id: "new",
          name: "New",
          enabled: true,
          replacement: null,
          input: ["text"],
        },
      ],
    },
    usage_scope: "local_device",
    phase: "paid",
    token_allowance: 5000000,
    allowance_expires_at: 9999999999,
  },
};
beforeEach(() => vi.clearAllMocks());
it("requires explicit replacement confirmation and leaves running turns alone", async () => {
  vi.mocked(companyModelsApi.clientStatus).mockResolvedValue(status);
  const onSelect = vi.fn();
  const { rerender } = render(
    <CompanyModelNotice
      modelRef="kxcz-company/old"
      scope="thread1"
      busy
      onSelect={onSelect}
    />,
  );
  const button = await screen.findByRole("button", {
    name: "companyModels.confirmReplacement:New",
  });
  expect(button).toBeDisabled();
  expect(onSelect).not.toHaveBeenCalled();
  rerender(
    <CompanyModelNotice
      modelRef="kxcz-company/old"
      scope="thread1"
      busy={false}
      onSelect={onSelect}
    />,
  );
  fireEvent.click(button);
  expect(onSelect).toHaveBeenCalledExactlyOnceWith("kxcz-company/new");
});
it("never overlays a personal model with a company outage", async () => {
  vi.mocked(companyModelsApi.clientStatus).mockResolvedValue({
    status: "COMPANY_AUTH_UNAVAILABLE",
    configuration: null,
  });
  render(
    <CompanyModelNotice
      modelRef="personal/my-model"
      scope="thread1"
      busy={false}
      onSelect={vi.fn()}
    />,
  );
  await act(async () => {});
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});
it("discards a late old-thread response after switching threads", async () => {
  let resolve!: (value: ClientModelStatus) => void;
  vi.mocked(companyModelsApi.clientStatus)
    .mockImplementationOnce(
      () =>
        new Promise((r) => {
          resolve = r;
        }),
    )
    .mockResolvedValueOnce({
      ...status,
      configuration: {
        ...status.configuration!,
        catalog: {
          ...status.configuration!.catalog,
          models: [
            {
              id: "new",
              name: "New",
              enabled: true,
              replacement: null,
              input: ["text"],
            },
          ],
        },
      },
    });
  const { rerender } = render(
    <CompanyModelNotice
      modelRef="kxcz-company/old"
      scope="old"
      busy={false}
      onSelect={vi.fn()}
    />,
  );
  rerender(
    <CompanyModelNotice
      modelRef="kxcz-company/new"
      scope="new"
      busy={false}
      onSelect={vi.fn()}
    />,
  );
  await act(async () => resolve(status));
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});
