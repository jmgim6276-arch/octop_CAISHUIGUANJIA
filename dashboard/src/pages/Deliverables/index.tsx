import { useEffect, useState } from "react";
import { Alert, Button, Empty, Input, Pagination, Spin } from "antd";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { request } from "../../api/request";
import PageShell from "../../layouts/PageShell";
import { DeliveryFiles, type Entry } from "../Chat/components/TurnDeliverables";
import styles from "./index.module.less";

type Version = Entry & { modified: number };
interface Delivery {
  agent_id: string;
  thread_id: string;
  agent_name: string;
  title?: string;
  latest: Version;
  older: Version[];
}
interface Result {
  rows: Delivery[];
  total: number;
}
const size = 20;

export default function DeliverablesPage() {
  const { t } = useTranslation();
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [attempt, retry] = useState(0);
  const [data, setData] = useState<Result>();
  const [error, setError] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setData(undefined);
    setError(false);
    const timer = window.setTimeout(
      () => {
        const params = new URLSearchParams({
          q,
          limit: String(size),
          offset: String((page - 1) * size),
        });
        void request<Result>("/deliverables?" + params, { signal })
          .then((result) => {
            if (!signal.aborted) {
              if (page > 1 && !result.rows.length) setPage(1);
              else setData(result);
            }
          })
          .catch(() => {
            if (!signal.aborted) setError(true);
          });
      },
      q ? 220 : 0,
    );
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [attempt, page, q]);
  return (
    <PageShell title={t("nav.deliverables")} subtitle={t("delivery.note")}>
      <div className={styles.search}>
        <Input
          allowClear
          maxLength={256}
          value={q}
          placeholder={t("delivery.search")}
          aria-label={t("delivery.search")}
          onChange={(e) => {
            setQ(e.target.value);
            setPage(1);
          }}
        />
        {data && <span>{t("delivery.count", { count: data.total })}</span>}
      </div>
      {error ? (
        <Alert
          type="error"
          message={t("delivery.failure")}
          action={
            <Button onClick={() => retry((n) => n + 1)}>
              {t("delivery.retry")}
            </Button>
          }
        />
      ) : !data ? (
        <div className={styles.wait}>
          <Spin />
        </div>
      ) : !data.total ? (
        <Empty description={t(q ? "delivery.noResults" : "delivery.empty")} />
      ) : (
        data.rows.map(
          ({
            agent_id: agent,
            thread_id: thread,
            title,
            agent_name,
            latest,
            older,
          }) => {
            const file = (entry: Version) => (
              <DeliveryFiles
                key={entry.id}
                agentId={agent}
                threadId={thread}
                rows={[entry]}
                heading={
                  <span className={styles.heading}>
                    <span>
                      {agent_name} ·{" "}
                      {new Date(entry.modified * 1000).toLocaleString()}
                    </span>
                    <Link
                      to={
                        "/chat/" +
                        encodeURIComponent(agent) +
                        "/" +
                        encodeURIComponent(thread)
                      }
                    >
                      {t("delivery.source")} ·{" "}
                      {title || t("conversations.unnamed")}
                    </Link>
                  </span>
                }
              />
            );
            return (
              <article
                key={thread + "-" + latest.id}
                className={styles.document}
              >
                {file(latest)}
                {!!older.length && (
                  <details>
                    <summary>
                      {t("delivery.older")} ({older.length})
                    </summary>
                    {older.map(file)}
                  </details>
                )}
              </article>
            );
          },
        )
      )}
      {data && data.total > size && (
        <Pagination
          current={page}
          pageSize={size}
          showSizeChanger={false}
          total={data.total}
          onChange={setPage}
        />
      )}
    </PageShell>
  );
}
