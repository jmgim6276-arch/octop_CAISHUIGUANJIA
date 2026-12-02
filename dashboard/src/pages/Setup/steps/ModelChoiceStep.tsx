import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Segmented,
  Select,
  Space,
  Spin,
  Typography,
} from "antd";
import { useTranslation } from "react-i18next";
import { resolveSetupProbeToken, wizardApi } from "../wizardClient";
import type { CompanyModelChoices, ProviderDraft } from "../wizardClient";
import ModelStep from "./ModelStep";
import styles from "../setup.module.less";

interface Props {
  onBack: () => void;
  onSkip: () => void;
  onContinue: (draft: ProviderDraft) => void;
  onCompanyContinue: (modelId: string) => void;
}

export default function ModelChoiceStep(props: Props) {
  const { t } = useTranslation();
  const [choices, setChoices] = useState<CompanyModelChoices | null>(null);
  const [mode, setMode] = useState("company");
  const [error, setError] = useState(false);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setChoices(null);
    setError(false);
    void (async () => {
      try {
        const token = await resolveSetupProbeToken();
        if (!token) throw new Error("setup session expired");
        const result = await wizardApi.companyModels(token);
        if (cancelled) return;
        setChoices(result);
        setMode(result.available ? "company" : "custom");
      } catch {
        if (!cancelled) {
          setError(true);
          setMode("custom");
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [retry]);

  if (!choices && !error) return <Spin />;

  return (
    <div className={styles.modelStep}>
      <div className={styles.modelChoiceHeader}>
        <div>
          <Typography.Title level={4} style={{ margin: "0 0 8px" }}>
            {t("wizard.company.title")}
          </Typography.Title>
          <Typography.Text type="secondary">
            {t("wizard.company.intro")}
          </Typography.Text>
        </div>
        {error ? (
          <Alert
            type="warning"
            showIcon
            message={t("wizard.company.loadFailed")}
            action={
              <Button onClick={() => setRetry((value) => value + 1)}>
                {t("common.retry")}
              </Button>
            }
          />
        ) : !choices?.available ? (
          <Alert
            type="info"
            showIcon
            message={t("wizard.company.unavailable")}
          />
        ) : null}
        <Segmented
          aria-label={t("wizard.company.source")}
          value={mode}
          onChange={(value) => setMode(String(value))}
          options={[
            {
              label: t("wizard.company.recommended"),
              value: "company",
              disabled: !choices?.available,
            },
            { label: t("wizard.company.custom"), value: "custom" },
          ]}
        />
      </div>
      {mode === "company" && choices?.available ? (
        <div className={styles.companyModelContent}>
          <CompanyModelPicker
            choices={choices}
            onBack={props.onBack}
            onSkip={props.onSkip}
            onContinue={props.onCompanyContinue}
          />
        </div>
      ) : (
        <ModelStep
          onBack={props.onBack}
          onSkip={props.onSkip}
          onContinue={props.onContinue}
        />
      )}
    </div>
  );
}

export function CompanyModelPicker({
  choices,
  onBack,
  onSkip,
  onContinue,
}: {
  choices: CompanyModelChoices;
  onBack: () => void;
  onSkip: () => void;
  onContinue: (modelId: string) => void;
}) {
  const { t } = useTranslation();
  const [selected, setSelected] = useState<string | undefined>(
    choices.default_model ?? undefined,
  );
  return (
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Typography.Text>{t("wizard.company.noKeyNeeded")}</Typography.Text>
      <div>
        <label htmlFor="company-model-choice">
          {t("wizard.company.model")}
        </label>
        <Select
          id="company-model-choice"
          style={{ width: "100%", marginTop: 8 }}
          value={selected}
          placeholder={t("wizard.company.modelPlaceholder")}
          onChange={setSelected}
          options={choices.models.map((model) => ({
            value: model.id,
            label: model.name,
          }))}
        />
      </div>
      <Space wrap>
        <Button onClick={onBack}>{t("common.back")}</Button>
        <Button onClick={onSkip}>{t("wizard.company.later")}</Button>
        <Button
          type="primary"
          disabled={!selected}
          onClick={() => selected && onContinue(selected)}
        >
          {t("wizard.company.use")}
        </Button>
      </Space>
    </Space>
  );
}
