import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Checkbox,
  Empty,
  Form,
  Input,
  Modal,
  Pagination,
  Select,
  Space,
  Spin,
  Tag,
} from "antd";
import { useTranslation } from "react-i18next";
import { request, requestUpload, requestBlob } from "../../api/request";
import { parseApiError } from "../../utils/apiError";
import { Ask, download, root } from "./shared";
import styles from "./index.module.less";

const stages = [
  "待核实",
  "已确认",
  "方案沟通",
  "报价",
  "暂停",
  "成交",
  "失单",
  "排除",
  "已办理",
];
const reviews = ["待复核", "处理中", "已解除", "正常解释", "确认额外需求"];
const kinds = ["sales", "review", "service"] as const;
type Kind = (typeof kinds)[number];
type Update = {
  status: string;
  owner: string;
  note: string;
  next_date: string;
};
type Item = Update & {
  id: string;
  company: string;
  kind: Kind;
  title: string;
  reason: string;
  action: string;
  score: number;
  period: string;
};
type Scan = {
  scanned: number;
  items: Item[];
  issues: string[];
  checklist: { title: string; detail: string }[];
};
const path = root + "/opportunities";
const size = 10;
export function Opportunities({ cid }: { cid: string }) {
  const { t } = useTranslation();
  const [data, setData] = useState<Scan>();
  const [item, setItem] = useState<Item>();
  const [tab, setTab] = useState<Kind>("sales");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [busy, setBusy] = useState(false);
  const [file, setFile] = useState<File>();
  const [allowed, setAllowed] = useState(false);
  const [error, setError] = useState("");
  const [problem, setProblem] = useState("");
  const scope = "?customer_id=" + encodeURIComponent(cid);
  useEffect(() => {
    let active = true;
    request<Scan>(path + scope)
      .then((res) => {
        if (active) setData(res);
      })
      .catch(() => {
        if (active) setError(t("taxDesk.loadError"));
      });
    return () => {
      active = false;
    };
  }, [scope, t]);
  async function template() {
    try {
      download(await requestBlob(path + "/template"), "opportunities.xlsx");
    } catch {
      setError(t("taxDesk.loadError"));
    }
  }
  async function scan() {
    if (!file) return;
    setBusy(true);
    setError("");
    try {
      const body = new FormData();
      body.append("file", file);
      const res = await requestUpload<Scan>(
        path + scope + "&authorized=" + String(allowed),
        body,
      );
      setData(res);
      setFile(undefined);
      setAllowed(false);
      setPage(1);
      setQuery("");
      setTab(kinds.find((k) => res.items.some((i) => i.kind === k)) || "sales");
    } catch (e) {
      setError(parseApiError(e)?.message || t("taxDesk.invalidFile"));
    } finally {
      setBusy(false);
    }
  }
  async function save(update: Update) {
    if (!item) return;
    setBusy(true);
    setProblem("");
    try {
      const res = await request<Scan>(
        path + "/" + encodeURIComponent(item.id) + scope,
        { method: "PATCH", body: JSON.stringify(update) },
      );
      setData(res);
      setItem(undefined);
      setPage(1);
    } catch (e) {
      setProblem(parseApiError(e)?.message || t("taxDesk.saveError"));
    } finally {
      setBusy(false);
    }
  }
  if (!data) return error ? <Alert type="error" message={error} /> : <Spin />;
  const visible = data.items.filter(
    (i) =>
      i.kind === tab &&
      [i.company, i.title, i.status, i.owner]
        .join(" ")
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  );
  return (
    <>
      <h3>{t("taxDesk.scanTitle")}</h3>
      <p className={styles.hint}>
        {t("taxDesk." + (cid ? "single" : "multiple"))} {t("taxDesk.local")}
      </p>
      <div className={styles.tool}>
        <Button onClick={template}>{t("taxDesk.template")}</Button>
        <label className={styles.upload}>
          {file?.name || t("taxDesk.selectFile")}
          <input
            type="file"
            disabled={busy}
            accept=".xlsx"
            aria-label={t("taxDesk.selectFile")}
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              setAllowed(false);
              const ok = f && /\.xlsx$/i.test(f.name) && f.size <= 5242880;
              setFile(ok ? f : undefined);
              setError(ok ? "" : t("taxDesk.invalidFile"));
            }}
          />
        </label>
        <Button
          type="primary"
          disabled={!file}
          loading={busy && !item}
          onClick={scan}
        >
          {t("taxDesk.scan")}
        </Button>
      </div>
      <Checkbox
        checked={allowed}
        disabled={busy || !file}
        onChange={(e) => setAllowed(e.target.checked)}
      >
        {t("taxDesk.authorized")}
      </Checkbox>
      {file && <p className={styles.hint}>{t("taxDesk.replace")}</p>}
      {error && <Alert type="error" message={error} />}
      <details className={styles.report}>
        <summary>{t("taxDesk.dd")}</summary>
        {data.checklist.map((x) => (
          <p key={x.title}>
            <strong>{x.title}</strong>　{x.detail}
          </p>
        ))}
      </details>
      {!!data.issues.length && (
        <Alert
          type="warning"
          message={
            <details>
              <summary>
                {t("taxDesk.issues", { n: data.issues.length })}
              </summary>
              {data.issues.map((x, i) => (
                <p key={i}>{x}</p>
              ))}
            </details>
          }
        />
      )}
      <div className={styles.tool}>
        {kinds.map((k) => (
          <Button
            key={k}
            type={tab === k ? "primary" : "default"}
            onClick={() => {
              setTab(k);
              setPage(1);
            }}
          >
            {t("taxDesk." + k)} {data.items.filter((i) => i.kind === k).length}
          </Button>
        ))}
        <span>{t("taxDesk.scanned", { n: data.scanned })}</span>
      </div>
      <Input
        allowClear
        className={styles.search}
        placeholder={t("taxDesk.search")}
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setPage(1);
        }}
      />
      {!visible.length && <Empty description={t("taxDesk.none")} />}
      {visible.slice((page - 1) * size, page * size).map((i) => (
        <article key={i.id} className={styles.item}>
          <div>
            <Tag>{i.status}</Tag>
            <strong>
              {i.company} · {i.title}
            </strong>
            {i.period && (
              <span style={{ whiteSpace: "nowrap" }}> · {i.period}</span>
            )}
          </div>
          <p>{i.reason}</p>
          <p className={styles.hint}>{i.action}</p>
          <Space wrap>
            <span>
              {t("taxDesk.owner")}　{i.owner}
            </span>
            {!!i.next_date && (
              <span>
                {t("taxDesk.next")}　{i.next_date}
              </span>
            )}
            {i.kind === "sales" && (
              <span>
                {t("taxDesk.priority")}　{i.score}
              </span>
            )}
          </Space>
          {i.note && <p>{i.note}</p>}
          <div className={styles.tool}>
            <Button
              disabled={busy}
              onClick={() => {
                setItem(i);
                setProblem("");
              }}
            >
              {t("taxDesk.follow")}
            </Button>
            {i.kind === "sales" &&
              ["待核实", "已确认", "方案沟通", "报价"].includes(i.status) && (
                <Ask
                  summary={[
                    t("taxDesk.salesPrompt"),
                    [
                      "财务外包",
                      "证照续期",
                      "关联交易梳理",
                      "跨境财税咨询",
                      "业财诊断",
                      "回款管理",
                      "研发辅助账",
                      "库存清查",
                      "往来清理",
                      "合规托管",
                      "工商变更复核",
                    ].includes(i.title)
                      ? i.title
                      : "",
                    i.status,
                  ]
                    .filter(Boolean)
                    .join("\n")}
                />
              )}
          </div>
        </article>
      ))}
      <Pagination
        current={page}
        pageSize={size}
        showSizeChanger={false}
        hideOnSinglePage
        onChange={setPage}
        total={visible.length}
      />
      {item && (
        <Modal
          open
          title={item.company + " · " + item.title}
          footer={null}
          onCancel={() => {
            if (!busy) setItem(undefined);
          }}
        >
          <Form
            layout="vertical"
            initialValues={item}
            onFinish={save}
            disabled={busy}
          >
            <Form.Item label={t("taxDesk.status")} name="status">
              <Select
                options={(item.kind === "review" ? reviews : stages).map(
                  (value) => ({ value, label: value }),
                )}
              />
            </Form.Item>
            <Form.Item label={t("taxDesk.owner")} name="owner">
              <Input maxLength={128} />
            </Form.Item>
            <Form.Item label={t("taxDesk.next")} name="next_date">
              <Input type="date" />
            </Form.Item>
            <Form.Item label={t("taxDesk.note")} name="note">
              <Input.TextArea rows={3} maxLength={512} />
            </Form.Item>
            {problem && <Alert type="error" message={problem} />}
            <Button type="primary" htmlType="submit" loading={busy}>
              {t("taxDesk.save")}
            </Button>
          </Form>
        </Modal>
      )}
    </>
  );
}
