import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { agentChatApi } from "../../../api/modules/agentChat";
import type { OctopAgent } from "../../../context/AgentContext";
import { CUSTOMER_ZH_ONLY } from "../../../utils/localePrefs";
import { pickLocale, type LocalizedText } from "../../../utils/localizedText";
import type { WelcomeQuickCard } from "../components/WelcomeScreen";

interface WelcomePromptDto {
  title: LocalizedText;
  description: LocalizedText;
  prompt: LocalizedText;
  color?: string;
  icon_name?: string | null;
  expert?: string;
}

function mapQuickPrompts(
  prompts: WelcomePromptDto[] | undefined,
  locale: "zh" | "en",
): WelcomeQuickCard[] {
  const options = { crossFallback: !CUSTOMER_ZH_ONLY };
  return (prompts ?? []).map((p) => ({
    title: pickLocale(p.title, locale, options),
    description: pickLocale(p.description, locale, options),
    prompt: pickLocale(p.prompt, locale, options),
    color: p.color || "#e8f4ff",
    icon_name: p.icon_name ?? null,
    expertName: p.expert?.trim() || undefined,
  }));
}

export function useExpertChatWelcome(agent: OctopAgent | null): {
  quickCards: WelcomeQuickCard[];
  welcomeSuffix: string | null;
} {
  const { i18n } = useTranslation();
  const [welcome, setWelcome] = useState<{
    agentId: string;
    quickCards: WelcomeQuickCard[];
    welcomeSuffix: string | null;
  }>();

  useEffect(() => {
    let cancelled = false;
    const locale: "zh" | "en" = i18n.language.startsWith("zh") ? "zh" : "en";
    const agentId = agent?.agent_id;
    if (!agentId) {
      setWelcome(undefined);
      return;
    }

    void agentChatApi
      .welcome(agentId)
      .then((data) => {
        if (cancelled) return;
        setWelcome({
          agentId,
          quickCards: mapQuickPrompts(data.quick_prompts, locale),
          welcomeSuffix:
            pickLocale(data.welcome_message, locale, {
              crossFallback: false,
            }) || null,
        });
      })
      .catch(() => {
        if (!cancelled) {
          setWelcome(undefined);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [agent?.agent_id, i18n.language]);

  return welcome && welcome.agentId === agent?.agent_id
    ? welcome
    : { quickCards: [], welcomeSuffix: null };
}
