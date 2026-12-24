import { useState, useEffect } from "react";
import {
  Alert,
  Button,
  Checkbox,
  Form,
  InputNumber,
  Select,
  Space,
  Empty,
  Spin,
} from "antd";
import { useTranslation } from "react-i18next";
import { request } from "../../api/request";
import { Ask, money, root, download, ReportText } from "./shared";
import { advisorApi, type AdvisorReport } from "../../api/modules/taxAdvisor";
import { customersApi, type Customer } from "../../api/modules/customers";
import { useServerTimezone } from "../../hooks/useServerTimezone";
import { formatServerDateTime } from "../../utils/formatMessageTime";
import styles from "./index.module.less";

type Plan = {
  year: number;
  gross: number;
  months: number;
  social: number;
  fund: number;
  special: number;
  confirmed: boolean;
};
type Result = {
  monthly_salary: number;
  annual_salary: number;
  bonus: number;
  tax: number;
  net: number;
  method: "merged" | "separate";
  savings: number;
  merged_tax: number;
  separate_tax: number;
  contributions: number;
  deductions: number;
  notes: string[];
  engine_version: string;
};
type Snapshot = { inputs: Plan; result: Result };
type Report = Snapshot & {
  id: string;
  customer_id: string;
  created_at: number;
  name: string;
};

const fields = ["gross", "social", "fund", "special"] as const;
const amounts = [
  "annual_salary",
  "monthly_salary",
  "bonus",
  "contributions",
  "deductions",
  "merged_tax",
  "separate_tax",
  "tax",
  "net",
  "savings",
] as const;
function Comparison({ data, name = "" }: { data: Snapshot; name?: string }) {
  const { t } = useTranslation();
  const { inputs: p, result: r } = data;
  const lines = amounts.map((k) => [t("taxDesk." + k), money(r[k])]);
  const summary = [
    t("taxDesk.prompt"),
    p.year + " · " + t("taxDesk.yuan"),
    t("taxDesk.months") + " " + p.months,
    t("taxDesk.gross") + " " + money(p.gross),
    t("taxDesk." + r.method),
    ...lines.map((l) => l.join("  ")),
    ...r.notes.map((k) => t("taxDesk." + k)),
  ].join("\n");
  const save = () =>
    download(
      new Blob(
        [
          "\ufeff",
          [
            t("taxDesk.title") + " · " + t("taxDesk.annual"),
            name,
            p.year + " · " + t("taxDesk.yuan"),
            t("taxDesk.months") + " " + p.months,
            ...fields.map((k) => t("taxDesk." + k) + "  " + money(p[k])),
            t("taxDesk." + r.method),
            ...lines.map((l) => l.join("  ")),
            ...r.notes.map((k) => t("taxDesk." + k)),
            r.engine_version,
          ].join("\r\n"),
        ],
        { type: "text/plain;charset=utf-8" },
      ),
      "annual-" + p.year + ".txt",
    );
  return (
    <div>
      <h3>{t("taxDesk." + r.method)}</h3>
      <p className={styles.hint}>
        {p.year} · {t("taxDesk.gross")} {money(p.gross)} · {p.months}{" "}
        {t("taxDesk.monthUnit")}
      </p>
      {r.notes.includes("partial_year") && (
        <Alert type="warning" message={t("taxDesk.partial_year")} />
      )}
      <dl className={styles.rows}>
        {lines.map(([l, v], i) => (
          <div key={l} className={i >= 7 ? styles.strong : undefined}>
            <dt>{l}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
      <ul className={styles.notes}>
        {r.notes
          .filter((k) => k !== "partial_year")
          .map((k) => (
            <li key={k}>{t("taxDesk." + k)}</li>
          ))}
      </ul>
      <Space wrap>
        <Ask summary={summary} />
        <Button onClick={save}>{t("taxDesk.download")}</Button>
      </Space>
    </div>
  );
}
export function Annual({
  cid,
  openReports,
}: {
  cid: string;
  openReports: () => void;
}) {
  const { t } = useTranslation();
  const [form] = Form.useForm<Plan>();
  const [data, setData] = useState<Snapshot>();
  const [busy, setBusy] = useState(false);
  const [savedFor, setSavedFor] = useState("");
  const saved = cid !== "" && savedFor === cid;
  const [error, setError] = useState("");
  async function calculate(p: Plan) {
    setBusy(true);
    setError("");
    setData(undefined);
    setSavedFor("");
    try {
      const result = await request<Result>(root + "/annual", {
        method: "POST",
        body: JSON.stringify(p),
      });
      setData({ inputs: p, result });
    } catch {
      setError(t("taxDesk.invalid"));
    } finally {
      setBusy(false);
    }
  }
  async function archive() {
    if (!data || !cid) return;
    setBusy(true);
    setError("");
    try {
      await request(root + "/reports", {
        method: "POST",
        body: JSON.stringify({ customer_id: cid, plan: data.inputs }),
      });
      setSavedFor(cid);
    } catch {
      setError(t("taxDesk.saveError"));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className={styles.sheet}>
      <Form
        layout="vertical"
        form={form}
        requiredMark={false}
        disabled={busy}
        onFinish={calculate}
        initialValues={{
          year: Math.min(2027, Math.max(2024, new Date().getFullYear())),
          months: 12,
        }}
        onValuesChange={(changed) => {
          setData(undefined);
          setSavedFor("");
          setError("");
          if (!("confirmed" in changed)) form.setFieldValue("confirmed", false);
        }}
      >
        <h3>{t("taxDesk.income")}</h3>
        <p className={styles.hint}>{t("taxDesk.scope")}</p>
        <div className={styles.pair}>
          <Form.Item label={t("taxDesk.year")} name="year">
            <Select
              options={[2024, 2025, 2026, 2027].map((value) => ({
                value,
                label: String(value),
              }))}
            />
          </Form.Item>
          <Form.Item
            label={t("taxDesk.months")}
            name="months"
            rules={[{ required: true, message: t("taxDesk.required") }]}
          >
            <InputNumber min={1} max={12} precision={0} />
          </Form.Item>
        </div>
        {fields.map((k, i) => (
          <Form.Item
            key={k}
            name={k}
            label={t("taxDesk." + k)}
            rules={[{ required: true, message: t("taxDesk.required") }]}
          >
            <InputNumber
              style={{ width: "100%" }}
              precision={2}
              min={i ? 0 : 0.01}
              max={5000000}
              placeholder={i ? t("taxDesk.zero") : t("taxDesk.grossExample")}
              suffix={t("taxDesk.yuan")}
            />
          </Form.Item>
        ))}
        <Form.Item
          name="confirmed"
          valuePropName="checked"
          rules={[
            {
              validator: (_, v) =>
                v === true
                  ? Promise.resolve()
                  : Promise.reject(new Error(t("taxDesk.confirmRequired"))),
            },
          ]}
        >
          <Checkbox>{t("taxDesk.confirm")}</Checkbox>
        </Form.Item>
        <Button type="primary" htmlType="submit" loading={busy && !data}>
          {t("taxDesk.calculate")}
        </Button>
      </Form>
      <section aria-live="polite" className={styles.outcome}>
        {error && <Alert type="error" message={error} />}
        {data ? (
          <>
            <Comparison data={data} />
            <div className={styles.actions}>
              {saved ? (
                <Button type="link" onClick={openReports}>
                  {t("taxDesk.saved")}
                </Button>
              ) : cid ? (
                <Button type="primary" onClick={archive} loading={busy}>
                  {t("taxDesk.archive")}
                </Button>
              ) : (
                <p className={styles.hint}>{t("taxDesk.chooseFirst")}</p>
              )}
            </div>
          </>
        ) : (
          <>
            <h3>{t("taxDesk.compare")}</h3>
            <p className={styles.hint}>{t("taxDesk.explain")}</p>
            <p>{t("taxDesk.example")}</p>
            <Button
              disabled={busy}
              onClick={() => {
                form.setFieldsValue({
                  gross: 480000,
                  months: 12,
                  social: 2200,
                  fund: 1600,
                  special: 2000,
                  confirmed: false,
                });
                setData(undefined);
                setError("");
              }}
            >
              {t("taxDesk.sample")}
            </Button>
          </>
        )}
        <p className={styles.foot}>
          <a
            target="_blank"
            rel="noreferrer"
            href="https://fgk.chinatax.gov.cn/zcfgk/c102416/c5211524/content.html"
          >
            {t("taxDesk.basis")}
          </a>
        </p>
      </section>
    </div>
  );
}

function OriginalFile({ row }: { row: AdvisorReport }) {
  const { t } = useTranslation();
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState(false);
  if (!row.filename) return null;
  async function retrieve() {
    if (!row.filename) return;
    setError(false);
    setBusy(true);
    try {
      download(await customersApi.file(row.id), row.filename);
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Space wrap>
      <Button onClick={retrieve} loading={busy}>
        {t("taxDesk.originalDownload")}
      </Button>
      {error && <span role="alert">{t("taxDesk.loadError")}</span>}
    </Space>
  );
}

function ConfirmReport({
  row,
  customers,
  refresh,
}: {
  row: AdvisorReport;
  customers: Customer[];
  refresh: () => void;
}) {
  const { t } = useTranslation();
  const [target, select] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  async function assign() {
    if (!target) return;
    setBusy(true);
    setError(false);
    try {
      await customersApi.assign(row.id, [{ customer_id: target, excerpt: "" }]);
      refresh();
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className={styles.report}>
      <b>
        {[row.title, row.company, row.credit_code, row.period]
          .filter(Boolean)
          .join(" · ")}
      </b>
      <p>{t("taxDesk.pendingReason." + (row.pending_reason || "unmatched"))}</p>
      <Space wrap>
        <OriginalFile row={row} />
        <Select
          style={{ width: 260, maxWidth: "100%" }}
          showSearch
          optionFilterProp="label"
          placeholder={t("taxDesk.nativeCustomer")}
          aria-label={t("taxDesk.nativeCustomer")}
          options={customers.map((c) => ({
            value: c.id,
            label: c.name + (c.tax_id ? " · " + c.tax_id : ""),
          }))}
          value={target}
          onChange={select}
        />
        <Button
          type="primary"
          disabled={!target}
          onClick={assign}
          loading={busy}
        >
          {t("taxDesk.confirmNative")}
        </Button>
      </Space>
      {error && (
        <Alert type="warning" message={t("taxDesk.customerMismatch")} />
      )}
    </div>
  );
}

export function Reports({
  cid,
  customers = [],
}: {
  cid: string;
  customers?: Customer[];
}) {
  const { t } = useTranslation();
  const timezone = useServerTimezone();
  const [rows, setRows] = useState<(Report | AdvisorReport)[]>();
  const [pending, setPending] = useState<AdvisorReport[]>([]);
  const [revision, refresh] = useState(0);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    Promise.allSettled([
      request<Report[]>(
        root + "/reports?customer_id=" + encodeURIComponent(cid),
      ),
      advisorApi.reports(cid),
      cid ? Promise.resolve([]) : advisorApi.pending(),
    ]).then(([annual, advisor, unassigned]) => {
      if (!active) return;
      setFailed(
        annual.status === "rejected" ||
          advisor.status === "rejected" ||
          unassigned.status === "rejected",
      );
      setPending(unassigned.status === "fulfilled" ? unassigned.value : []);
      setRows(
        [
          ...(annual.status === "fulfilled" ? annual.value : []),
          ...(advisor.status === "fulfilled" ? advisor.value : []),
        ].sort((a, b) => b.created_at - a.created_at),
      );
    });
    return () => {
      active = false;
    };
  }, [cid, revision]);
  if (!rows) return <Spin />;
  if (!rows.length && !failed && !pending.length)
    return <Empty description={t("taxDesk.noReports")} />;
  return (
    <>
      {failed && <Alert type="error" message={t("taxDesk.loadError")} />}
      {!!pending.length && (
        <section>
          <h3>
            {t("taxDesk.pendingReports")} · {pending.length}
          </h3>
          {pending.map((row) => (
            <ConfirmReport
              key={row.id}
              row={row}
              customers={customers}
              refresh={() => refresh((n) => n + 1)}
            />
          ))}
        </section>
      )}
      <p className={styles.hint}>{t("taxDesk.private")}</p>
      {rows.map((row) =>
        "kind" in row ? (
          <details key={row.id} className={styles.report}>
            <summary>
              {[
                row.name,
                row.period,
                row.title,
                formatServerDateTime(row.created_at, timezone),
              ]
                .filter(Boolean)
                .join("　")}
            </summary>
            <OriginalFile row={row} />
            <ReportText
              title={row.title}
              text={row.reportText}
              summary={row.summary}
            />
          </details>
        ) : (
          <details key={row.id} className={styles.report}>
            <summary>
              {row.name} {row.inputs.year} · {t("taxDesk.annual")}{" "}
              {formatServerDateTime(row.created_at, timezone)}
            </summary>
            <p className={styles.hint}>
              {fields
                .slice(1)
                .map((k) => t("taxDesk." + k) + " " + money(row.inputs[k]))
                .join(" · ")}{" "}
              · {row.result.engine_version}
            </p>
            <Comparison data={row} name={row.name} />
          </details>
        ),
      )}
    </>
  );
}
