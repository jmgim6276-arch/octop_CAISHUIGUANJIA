import { expect, it } from "vitest";
import i18next from "i18next";
import { contentError } from "./contentError";

it("uses localized recovery text for transport failures and known API codes", async () => {
  const i18n = i18next.createInstance();
  await i18n.init({
    lng: "zh",
    resources: {
      zh: {
        translation: {
          apiErrors: { COMPANY_CONTENT_INVALID: "草稿已变化，请重新加载。" },
        },
      },
    },
  });
  expect(
    contentError(
      new Error("Request failed: 500 Internal Server Error"),
      "内容加载失败，请重新加载。",
      i18n.t,
    ),
  ).toBe("内容加载失败，请重新加载。");
  expect(
    contentError(
      new Error(
        '400 - {"error":{"code":"COMPANY_CONTENT_INVALID","message":"invalid revision"}}',
      ),
      "保存失败",
      i18n.t,
    ),
  ).toBe("草稿已变化，请重新加载。");
});
