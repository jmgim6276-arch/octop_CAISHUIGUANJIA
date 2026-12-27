import { render, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { agentChatApi } from "./api/modules/agentChat";
import LanguageSwitcher from "./components/LanguageSwitcher";
import i18n, {
  ensureLocaleBundle,
  initI18n,
  refreshServerLabels,
} from "./i18n";
import { useExpertChatWelcome } from "./pages/Chat/hooks/useExpertQuickCards";
import { resolveTaskExamples } from "./pages/Control/CronJobs/taskExamples";
import LanguagePage from "./pages/Settings/Language";
import { applyGuestLocale, applyUserLocale } from "./utils/locale";
import {
  CUSTOMER_ZH_ONLY,
  resolveInitialLocale,
  speechLocaleFromUi,
  UI_LOCALE_STORAGE_KEY,
} from "./utils/localePrefs";

describe.runIf(CUSTOMER_ZH_ONLY)("customer-zh", () => {
  afterEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it.each(["en-US", "de-DE"])("starts in Chinese on %s", (language) => {
    vi.stubGlobal("navigator", { language, languages: [language] });
    expect(resolveInitialLocale()).toBe("zh");
    expect(speechLocaleFromUi(language)).toBe("zh-CN");
  });

  it("ignores old English preferences at login and logout, including label refresh", async () => {
    localStorage.setItem(UI_LOCALE_STORAGE_KEY, "en");
    vi.stubGlobal("BASE_URL", "");
    const fetchMock = vi.fn(async (url: string, _options?: RequestInit) =>
      Response.json(
        url.endsWith("/setup/status")
          ? { setup_required: false }
          : { locale: "zh", labels: { demo: "中文示例" } },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
    await initI18n();
    expect(i18n.language).toBe("zh");
    expect(await applyUserLocale("en")).toBe("zh");
    await ensureLocaleBundle("en");
    await refreshServerLabels("en");
    expect(i18n.t("tools.demo")).toBe("中文示例");
    expect(i18n.t("skills.demo")).toBe("中文示例");
    expect(i18n.hasResourceBundle("en", "translation")).toBe(false);
    expect(await applyGuestLocale()).toBe("zh");
    expect(document.documentElement.lang).toBe("zh-CN");
    expect(localStorage.getItem(UI_LOCALE_STORAGE_KEY)).toBe("en");
    const calls = fetchMock.mock.calls.filter(([url]) =>
      url.includes("/i18n/"),
    );
    expect(calls.length).toBeGreaterThanOrEqual(2);
    for (const [, options] of calls) {
      expect(new Headers(options?.headers).get("accept-language")).toBe("zh");
    }
  });

  it("does not switch to English when scheduled examples lack Chinese text", () => {
    const examples = { en: ["Check vouchers"] };
    expect(resolveTaskExamples(examples, "zh", ["核对凭证"])).toEqual([]);
    expect(
      resolveTaskExamples({ ...examples, zh: ["核对凭证"] }, "en", []),
    ).toEqual(["核对凭证"]);
  });

  it("does not offer auxiliary language controls", () => {
    const { container } = render(
      <>
        <LanguageSwitcher />
        <LanguagePage />
      </>,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("takes Chinese quick prompts and never substitutes an English-only prompt", async () => {
    const agent = { agent_id: "fixture" } as NonNullable<
      Parameters<typeof useExpertChatWelcome>[0]
    >;
    const bilingual = { zh: "核对凭证", en: "Review the vouchers" };
    const foreign = { en: "Foreign example" };
    vi.spyOn(agentChatApi, "welcome").mockResolvedValue({
      welcome_message: foreign,
      quick_prompts: [
        { title: bilingual, description: bilingual, prompt: bilingual },
        { title: foreign, description: foreign, prompt: foreign },
      ],
    });
    const { result } = renderHook(() => useExpertChatWelcome(agent));
    await waitFor(() => expect(result.current.quickCards).toHaveLength(2));
    expect(result.current.quickCards[0].prompt).toBe("核对凭证");
    expect(result.current.quickCards[1]).toMatchObject({
      title: "",
      description: "",
      prompt: "",
    });
    expect(result.current.welcomeSuffix).toBeNull();
  });
});
