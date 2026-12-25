import { useEffect, useState } from "react";
import { Alert, Button, Checkbox, Form, Select, Spin } from "antd";
import { useTranslation } from "react-i18next";
import {
  advisorApi,
  type AnalysisKind,
  type AnalysisOptions,
  type AnalysisResult,
} from "../../api/modules/taxAdvisor";
import { advisorError } from "./errors";
import { ReportText, type ReportActions } from "./shared";
import styles from "./index.module.less";

const parameters = [
  "industry",
  "taxpayerType",
  "enterpriseSize",
  "region",
] as const;
const slots = ["first", "second"] as const;

export function Analysis({
  kind,
  cid,
  openReports,
}: ReportActions & { kind: AnalysisKind }) {
  const { t } = useTranslation();
  const [options, setOptions] = useState<AnalysisOptions | null>();
  const [files, setFiles] = useState<
    Partial<Record<(typeof slots)[number], File>>
  >({});
  const [parametersForm] = Form.useForm();
  const [busy, setBusy] = useState(false);
  const [savedFor, setSavedFor] = useState("");
  const [error, setError] = useState("");
  const [result, setResult] = useState<AnalysisResult>();
  const financial = kind === "financial";
  const fields = financial ? parameters : parameters.slice(0, 1);
  useEffect(() => {
    let active = true;
    advisorApi
      .options()
      .then((data) => {
        if (active) setOptions(data);
      })
      .catch(() => {
        if (active) setOptions(null);
      });
    return () => {
      active = false;
    };
  }, []);
  function reset() {
    setResult(undefined);
    setSavedFor("");
    setError("");
    parametersForm.setFieldValue("confirmed", false);
  }
  async function run(customerId?: string) {
    if (busy) return;
    if (!files.first && (financial || !files.second)) {
      setError(t("taxDesk." + kind + "Required"));
      return;
    }
    const body = new FormData();
    for (const slot of slots) {
      const file = files[slot];
      if (!file) continue;
      if (
        !file.size ||
        file.size > 30 * 1024 * 1024 ||
        !(financial ? /\.(xlsx?|pdf)$/i : /\.xlsx?$/i).test(file.name)
      ) {
        setError(t("taxDesk.invalidFile"));
        return;
      }
      body.append(slot, file);
    }
    for (const field of fields)
      body.append(field, parametersForm.getFieldValue(field));
    body.append("module", kind);
    body.append("confirmed", "true");
    if (customerId) body.append("customer_id", customerId);
    setBusy(true);
    setError("");
    try {
      const data = await advisorApi.analyze(body);
      setResult(data);
      setSavedFor(customerId ?? "");
    } catch (err) {
      setError(
        advisorError(err, t, customerId ? "saveError" : "analysisError"),
      );
    } finally {
      setBusy(false);
    }
  }
  if (options === undefined) return <Spin />;
  if (!options)
    return <Alert showIcon type="error" message={t("taxDesk.loadError")} />;
  return (
    <>
      <Form
        form={parametersForm}
        layout="vertical"
        requiredMark={false}
        disabled={busy}
        onFinish={() => run(cid)}
        onValuesChange={(changed) => {
          if (!("confirmed" in changed)) reset();
          else if (!changed.confirmed) setResult(undefined);
        }}
      >
        <p className={styles.hint}>{t("taxDesk." + kind + "Hint")}</p>
        <div className={styles.fileGrid}>
          {slots.map((slot) => (
            <div key={slot} className={styles.file}>
              <label htmlFor={"tax-" + slot}>
                {t(
                  "taxDesk." +
                    (financial
                      ? slot === "first"
                        ? "statements"
                        : "supplement"
                      : slot === "first"
                      ? "purchase"
                      : "sales"),
                )}
              </label>
              <input
                id={"tax-" + slot}
                type="file"
                disabled={busy}
                accept={financial ? ".xls,.xlsx,.pdf" : ".xls,.xlsx"}
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  setFiles({ ...files, [slot]: file });
                  reset();
                }}
              />
              {files[slot] && (
                <Button
                  size="small"
                  onClick={() => {
                    const input = document.getElementById(
                      "tax-" + slot,
                    ) as HTMLInputElement;
                    input.value = "";
                    setFiles({ ...files, [slot]: undefined });
                    reset();
                  }}
                >
                  {t("taxDesk.remove")}
                </Button>
              )}
            </div>
          ))}
        </div>
        <div className={styles.fieldGrid}>
          {fields.map((field) => (
            <Form.Item
              key={field}
              name={field}
              label={t("taxDesk." + field)}
              rules={[{ required: true, message: t("taxDesk.required") }]}
            >
              <Select
                showSearch
                optionFilterProp="label"
                options={options[field]}
              />
            </Form.Item>
          ))}
        </div>
        <Form.Item
          name="confirmed"
          valuePropName="checked"
          rules={[
            {
              validator: (_, v) =>
                v === true
                  ? Promise.resolve()
                  : Promise.reject(new Error(t("taxDesk.confirmFiles"))),
            },
          ]}
        >
          <Checkbox>{t("taxDesk.confirmFiles")}</Checkbox>
        </Form.Item>
        {cid && <p className={styles.hint}>{t("taxDesk.autoSaveHint")}</p>}
        <Button loading={busy && !result} type="primary" htmlType="submit">
          {t("taxDesk.analyze")}
        </Button>
      </Form>
      <section className={styles.analysis} aria-live="polite">
        {error && <Alert type="error" message={error} showIcon />}
        {result && (
          <>
            <h3>{result.title}</h3>
            <p>{[result.company, result.period].filter(Boolean).join(" · ")}</p>
            <ReportText
              title={result.title}
              text={result.reportText}
              summary={result.summary}
              archive={{
                cid,
                openReports,
                saved: !!cid && cid === savedFor,
                saving: busy,
                save: () => run(cid),
              }}
            />
          </>
        )}
      </section>
    </>
  );
}
