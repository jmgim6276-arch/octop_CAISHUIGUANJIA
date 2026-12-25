import { useEffect, useRef, useState } from "react";
import { Alert, Button, Checkbox, Select, Spin } from "antd";
import { ArrowLeft } from "lucide-react";
import { useTranslation } from "react-i18next";
import {
  advisorApi,
  type TaxCalculation,
  type TaxField,
  type TaxResult,
  type TaxScenario,
} from "../../api/modules/taxAdvisor";
import { advisorError } from "./errors";
import { type ReportActions, ReportText, money } from "./shared";
import { ScenarioCatalog } from "./ScenarioCatalog";
import styles from "./index.module.less";

type Unit = TaxCalculation["unit"];
const dateString = (n: number) =>
  String(n).replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3");
const divisor = (unit: Unit) => (unit === "万元" ? 10000 : 1);

function MoneyInput({
  field,
  name,
  unit,
}: {
  field: TaxField;
  name: string;
  unit: Unit;
}) {
  // Keep the original digits when switching between units, including for pre-filled amounts.
  const [amount, setAmount] = useState({
    raw: field.hasDefault ? String(field.defaultValue) : "",
    base: 1,
  });
  const scale = divisor(unit);
  const value =
    !amount.raw || amount.base === scale
      ? amount.raw
      : String(
          Number(
            ((Number(amount.raw) * amount.base) / scale).toFixed(
              scale === 1 ? 2 : 6,
            ),
          ),
        );
  return (
    <input
      required
      type="number"
      name={name}
      value={value}
      min={field.minimum / scale}
      max={field.maximum / scale}
      step={0.01 / scale}
      onChange={(e) => setAmount({ raw: e.target.value, base: scale })}
    />
  );
}

function Inputs({
  fields,
  unit,
  prefix,
}: {
  fields: TaxField[];
  unit: Unit;
  prefix: string;
}) {
  return (
    <div className={styles.fieldGrid}>
      {fields.map((field) => {
        const name = prefix + field.id;
        const initial = field.hasDefault ? field.defaultValue : "";
        return (
          <label key={name}>
            <span>
              {field.label}
              {field.kind === "money" && " (" + unit + ")"}
            </span>
            {field.kind === "choice" ? (
              <select required name={name} defaultValue={initial}>
                <option value="" disabled>
                  —
                </option>
                {field.options.map((option, index) => (
                  <option key={index} value={field.optionValues[index]}>
                    {option}
                  </option>
                ))}
              </select>
            ) : field.kind === "date" ? (
              <input
                type="date"
                name={name}
                required
                defaultValue={
                  field.hasDefault ? dateString(field.defaultValue) : ""
                }
                min={dateString(field.minimum)}
                max={dateString(field.maximum)}
              />
            ) : field.kind === "money" ? (
              <MoneyInput name={name} field={field} unit={unit} />
            ) : (
              <input
                type="number"
                required
                name={name}
                defaultValue={initial}
                min={field.minimum}
                max={field.maximum}
                step={field.integer || field.id === "months" ? 1 : "any"}
              />
            )}
            {field.hint && <small className={styles.hint}>{field.hint}</small>}
          </label>
        );
      })}
    </div>
  );
}

function readInputs(data: FormData, fields: TaxField[], prefix: string) {
  return Object.fromEntries(
    fields.map((field) => {
      const raw = String(data.get(prefix + field.id));
      return [
        field.id,
        Number(field.kind === "date" ? raw.replaceAll("-", "") : raw),
      ];
    }),
  );
}

function Results({
  result,
  archive,
}: {
  result: TaxResult;
  archive: NonNullable<React.ComponentProps<typeof ReportText>["archive"]>;
}) {
  const { t } = useTranslation();
  const values = result.rows.map((row) => [
    row.label,
    money(row.value) + (row.percent ? "%" : " " + t("taxDesk.yuan")),
  ]);
  const content = [result.reportText, result.detailText].filter(Boolean);
  return (
    <div>
      <h3>{result.title}</h3>
      {result.conclusion && <p>{result.conclusion}</p>}
      {values.length > 0 && (
        <dl className={styles.rows}>
          {values.map(([label, value], i) => (
            <div key={i}>
              <dt title={result.rows[i].explanation}>{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      )}
      {result.notes.length > 0 && (
        <ul className={styles.notes}>
          {result.notes.map((note, i) => (
            <li key={i}>{note}</li>
          ))}
        </ul>
      )}
      <ReportText
        title={result.title}
        text={[...new Set(content)].join("\n")}
        summary={result.summary}
        archive={archive}
      />
    </div>
  );
}

function Calculation({
  scenario,
  cid,
  openReports,
}: ReportActions & { scenario: TaxScenario }) {
  const { t } = useTranslation();
  const [unit, setUnit] = useState<Unit>("元");
  const [confirmed, setConfirmed] = useState(false);
  const [output, setOutput] = useState<{
    request: TaxCalculation;
    result: TaxResult;
  }>();
  const [savedFor, setSavedFor] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const equity = scenario.id === "equity-structure";
  const minRows = scenario.id === "people-planning" || equity ? 2 : 1;
  const [rows, setRows] = useState(() =>
    Array.from({ length: minRows }, (_, i) => i),
  );
  const nextRow = useRef(minRows);
  const [partnership, setPartnership] = useState(
    scenario.fields.find((f) => f.id === "targetType")?.defaultValue === 1,
  );
  function invalidate() {
    setConfirmed(false);
    setOutput(undefined);
    setError("");
    setSavedFor("");
  }
  async function run(request: TaxCalculation, id?: string) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await advisorApi.calculate(request, id);
      setOutput({ request, result });
      setSavedFor(id ?? "");
    } catch (err) {
      setError(advisorError(err, t, id ? "saveError" : "calcError"));
    } finally {
      setBusy(false);
    }
  }
  function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!confirmed || busy) return;
    const data = new FormData(e.currentTarget);
    const values = readInputs(data, scenario.fields, "v-");
    const request: TaxCalculation = {
      scenarioId: scenario.id,
      values,
      unit,
      confirmed: true,
    };
    if (scenario.recordColumns.length) {
      request.records = rows.map((row) =>
        readInputs(data, scenario.recordColumns, "r" + row + "-"),
      );
    }
    if (equity) {
      request.shareholders = rows.map((row) => ({
        type: Number(data.get("type" + row)),
        share: Number(data.get("share" + row)),
        generalPartner: values.targetType === 1 && data.has("partner" + row),
      }));
    }
    void run(request, cid);
  }
  return (
    <div className={styles.sheet}>
      <form onSubmit={submit}>
        <fieldset
          disabled={busy}
          className={styles.taxFields}
          onChange={(e) => {
            const field = e.target as HTMLInputElement;
            if (equity && field.name === "v-targetType")
              setPartnership(field.value === "1");
            invalidate();
          }}
        >
          <p>{scenario.description}</p>
          {scenario.basis && <p className={styles.hint}>{scenario.basis}</p>}
          {[...scenario.fields, ...scenario.recordColumns].some(
            (f) => f.kind === "money",
          ) && (
            <label className={styles.unit}>
              {t("taxDesk.unit")}
              <select
                value={unit}
                onChange={(e) => setUnit(e.target.value as Unit)}
              >
                <option value="元">{t("taxDesk.yuan")}</option>
                <option value="万元">{t("taxDesk.tenThousand")}</option>
              </select>
            </label>
          )}
          <Inputs fields={scenario.fields} unit={unit} prefix="v-" />
          {(scenario.recordColumns.length > 0 || equity) && (
            <>
              {rows.map((row, index) => (
                <section key={row} className={styles.record}>
                  <div className={styles.recordTitle}>
                    {t(equity ? "taxDesk.owner" : "taxDesk.line")} {index + 1}
                    <Button
                      htmlType="button"
                      disabled={busy || rows.length <= minRows}
                      size="small"
                      onClick={() => {
                        invalidate();
                        setRows(rows.filter((r) => r !== row));
                      }}
                    >
                      {t("taxDesk.remove")}
                    </Button>
                  </div>
                  {equity ? (
                    <div className={styles.fieldGrid}>
                      <label>
                        {t("taxDesk.ownerType")}
                        <select name={"type" + row} required>
                          {["person", "company", "sole", "partnership"].map(
                            (k, i) => (
                              <option key={k} value={i}>
                                {t("taxDesk." + k)}
                              </option>
                            ),
                          )}
                        </select>
                      </label>
                      <label>
                        {t("taxDesk.share")}
                        <input
                          required
                          type="number"
                          min="0.01"
                          max="100"
                          step="0.01"
                          name={"share" + row}
                        />
                      </label>
                      {partnership && (
                        <label>
                          <span>
                            <input type="checkbox" name={"partner" + row} />{" "}
                            {t("taxDesk.partner")}
                          </span>
                        </label>
                      )}
                    </div>
                  ) : (
                    <Inputs
                      fields={scenario.recordColumns}
                      unit={unit}
                      prefix={"r" + row + "-"}
                    />
                  )}
                </section>
              ))}
              <Button
                htmlType="button"
                disabled={
                  busy || rows.length >= (equity ? 10 : scenario.recordLimit)
                }
                onClick={() => {
                  invalidate();
                  setRows([...rows, nextRow.current++]);
                }}
              >
                {t("taxDesk.addLine")}
              </Button>
            </>
          )}
        </fieldset>
        <div className={styles.confirmation}>
          <Checkbox
            disabled={busy}
            checked={confirmed}
            onChange={(e) => {
              invalidate();
              setConfirmed(e.target.checked);
            }}
          >
            {t("taxDesk.confirmInputs")} {cid && t("taxDesk.autoSaveHint")}
          </Checkbox>
        </div>
        <Button
          type="primary"
          htmlType="submit"
          loading={busy && !output}
          disabled={!confirmed || (busy && !!output)}
        >
          {t("taxDesk.calculate")}
        </Button>
      </form>
      <section className={styles.outcome} aria-live="polite">
        {error && <Alert showIcon type="error" message={error} />}
        {output ? (
          <Results
            result={output.result}
            archive={{
              cid,
              openReports,
              saved: !!cid && savedFor === cid,
              saving: busy,
              save: () => run(output.request, cid),
            }}
          />
        ) : (
          <>
            <h3>{t("taxDesk.result")}</h3>
            <p className={styles.hint}>{t("taxDesk.resultHint")}</p>
          </>
        )}
      </section>
    </div>
  );
}

export function SmartTax({
  query,
  clearQuery,
  ...actions
}: ReportActions & { query: string; clearQuery: () => void }) {
  const { t } = useTranslation();
  const [items, setItems] = useState<TaxScenario[] | null>();
  const [group, setGroup] = useState<TaxScenario[]>([]);
  const [selected, setSelected] = useState<TaxScenario>();
  useEffect(() => {
    let active = true;
    advisorApi
      .catalog()
      .then((data) => {
        if (active) setItems(data.scenarios);
      })
      .catch(() => {
        if (active) setItems(null);
      });
    return () => {
      active = false;
    };
  }, []);
  if (items === undefined) return <Spin />;
  if (!items?.length)
    return <Alert type="error" showIcon message={t("taxDesk.loadError")} />;
  if (!selected || query)
    return (
      <ScenarioCatalog
        query={query}
        scenarios={items}
        choose={(list) => {
          clearQuery();
          setGroup(list);
          setSelected(list[0]);
        }}
      />
    );
  return (
    <>
      <div className={styles.scenarios}>
        <Button
          icon={<ArrowLeft size={16} aria-hidden />}
          onClick={() => setSelected(undefined)}
        >
          {t("taxDesk.catalog")}
        </Button>
        {group.length > 1 ? (
          <Select
            showSearch
            optionFilterProp="label"
            aria-label={t("taxDesk.scenario")}
            value={selected.id}
            options={group.map((item) => ({
              value: item.id,
              label: item.title,
            }))}
            onChange={(id) => setSelected(group.find((item) => item.id === id))}
          />
        ) : (
          <strong>{selected.title}</strong>
        )}
      </div>
      <Calculation key={selected.id} scenario={selected} {...actions} />
    </>
  );
}
