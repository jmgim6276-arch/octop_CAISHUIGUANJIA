import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  Button,
  Empty,
  Input,
  Select,
  Skeleton,
  Tabs,
  Upload,
} from "antd";
import {
  ArrowLeft,
  RefreshCw,
  Search,
  Upload as UploadIcon,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import {
  companyContentApi as api,
  type ContentDetail,
  type ContentOverview,
  type ContentPreview,
} from "../../api/modules/companyContent";
import { contentError } from "./contentError";
import { useIsMobile } from "../../hooks/useIsMobile";
import ContentEditor, { type Selection } from "./ContentEditor";
import ReleasePanel, { PublishPreview } from "./ReleasePanel";
import styles from "./index.module.less";

export default function CompanyContentPanel({
  onDirty,
}: {
  onDirty: (dirty: boolean) => void;
}) {
  const { t } = useTranslation();
  const mobile = useIsMobile();
  const [overview, setOverview] = useState<ContentOverview | null>(null);
  const [draftId, setDraftId] = useState("");
  const [draft, setDraft] = useState<ContentDetail | null>(null);
  const [selection, setSelection] = useState<Selection | null>(null);
  const [kind, setKind] = useState<Selection["kind"]>("skills");
  const [search, setSearch] = useState("");
  const [tab, setTab] = useState("drafts");
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [version, setVersion] = useState("");
  const [minimum, setMinimum] = useState("");
  const [preview, setPreview] = useState<ContentPreview | null>(null);
  const alive = useRef(true);
  const detailRequest = useRef(0);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      detailRequest.current++;
    };
  }, []);
  const metadataDirty = Boolean(
    draft &&
      (version !== draft.catalog.version ||
        minimum !== draft.catalog.min_app_version),
  );
  const locked = busy || dirty || metadataDirty;
  useEffect(() => {
    onDirty(locked);
    return () => onDirty(false);
  }, [locked, onDirty]);
  useEffect(() => {
    if (!dirty && !metadataDirty) return;
    const prevent = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", prevent);
    return () => window.removeEventListener("beforeunload", prevent);
  }, [dirty, metadataDirty]);
  const load = useCallback(async () => {
    const value = await api.overview();
    if (alive.current) {
      setOverview(value);
      setDraftId((id) => id || value.drafts.at(-1)?.id || "");
    }
  }, []);
  const loadDraft = useCallback(
    async (id: string) => {
      const request = ++detailRequest.current;
      setLoading(true);
      try {
        const value = await api.draft(id);
        if (alive.current && request === detailRequest.current) {
          setDraft(value);
          setVersion(value.catalog.version);
          setMinimum(value.catalog.min_app_version);
        }
      } catch (err) {
        if (alive.current && request === detailRequest.current)
          setError(contentError(err, t("companyContent.loadFailed"), t));
      } finally {
        if (alive.current && request === detailRequest.current)
          setLoading(false);
      }
    },
    [t],
  );
  const refresh = useCallback(async () => {
    setError("");
    try {
      await load();
    } catch (err) {
      if (alive.current)
        setError(contentError(err, t("companyContent.loadFailed"), t));
    } finally {
      if (alive.current) setLoading(false);
    }
  }, [load, t]);
  useEffect(() => {
    void refresh();
  }, [refresh]);
  useEffect(() => {
    setDraft(null);
    setSelection(null);
    if (draftId) void loadDraft(draftId);
  }, [draftId, loadDraft]);
  const mutate = async (
    fn: () => Promise<unknown>,
    message = "",
    failure = t("companyContent.saveFailed"),
  ) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await fn();
      if (alive.current && message) setNotice(message);
    } catch (err) {
      if (alive.current) setError(contentError(err, failure, t));
    } finally {
      if (alive.current) setBusy(false);
    }
  };
  const reloadContents = () =>
    mutate(
      async () => {
        await load();
        if (draftId) await loadDraft(draftId);
      },
      "",
      t("companyContent.loadFailed"),
    );
  const rows =
    draft?.catalog[kind].filter((row) =>
      `${row.name} ${row.description}`
        .toLowerCase()
        .includes(search.toLowerCase()),
    ) || [];
  return (
    <div className={styles.content}>
      <div className={styles.titleRow}>
        <div>
          <h1>{t("companyContent.title")}</h1>
          <p className={styles.muted}>{t("companyContent.subtitle")}</p>
        </div>
        <div className={styles.actions}>
          <Button
            aria-label={t("companyContent.refresh")}
            icon={<RefreshCw size={16} />}
            disabled={locked}
            onClick={() => void reloadContents()}
          />
          <Upload
            accept=".zip"
            showUploadList={false}
            disabled={locked}
            beforeUpload={(file) => {
              void mutate(async () => {
                const added = await api.import(file);
                await load();
                setDraftId(added.id);
                setTab("drafts");
              }, t("companyContent.imported"));
              return false;
            }}
          >
            <Button icon={<UploadIcon size={16} />} disabled={locked}>
              {t("companyContent.import")}
            </Button>
          </Upload>
        </div>
      </div>
      {error && (
        <Alert
          type="error"
          showIcon
          message={error}
          className={styles.notice}
          action={
            <Button disabled={locked} onClick={() => void reloadContents()}>
              {t("companyContent.retry")}
            </Button>
          }
        />
      )}
      {notice && (
        <Alert
          type="success"
          showIcon
          message={notice}
          closable
          onClose={() => setNotice("")}
          className={styles.notice}
        />
      )}
      <Tabs
        activeKey={tab}
        onChange={setTab}
        items={["drafts", "releases", "receipts"].map((key) => ({
          key,
          label: t(`companyContent.${key}`),
          disabled: locked,
        }))}
      />
      {tab !== "drafts" ? (
        overview && (
          <ReleasePanel
            overview={overview}
            receipts={tab === "receipts"}
            refresh={load}
          />
        )
      ) : (
        <>
          {overview && overview.drafts.length > 0 && (
            <div className={styles.draftBar}>
              <div>
                <label className={styles.fieldLabel} htmlFor="content-draft">
                  {t("companyContent.draft")}
                </label>
                <Select
                  id="content-draft"
                  value={draftId || undefined}
                  onChange={setDraftId}
                  disabled={locked}
                  className={styles.fullWidth}
                  options={overview.drafts.map((d, i) => ({
                    value: d.id,
                    label: `${d.version} · ${t("companyContent.draftNumber", {
                      number: i + 1,
                    })}`,
                  }))}
                />
              </div>
              <div>
                <label className={styles.fieldLabel} htmlFor="content-version">
                  {t("companyContent.version")}
                </label>
                <Input
                  id="content-version"
                  value={version}
                  onChange={(e) => setVersion(e.target.value)}
                  disabled={!draft || busy || dirty}
                />
              </div>
              <div>
                <label className={styles.fieldLabel} htmlFor="content-minimum">
                  {t("companyContent.minimum")}
                </label>
                <Input
                  id="content-minimum"
                  value={minimum}
                  onChange={(e) => setMinimum(e.target.value)}
                  disabled={!draft || busy || dirty}
                />
              </div>
              {metadataDirty ? (
                <div className={styles.actions}>
                  <Button
                    disabled={busy}
                    onClick={() => {
                      setVersion(draft!.catalog.version);
                      setMinimum(draft!.catalog.min_app_version);
                    }}
                  >
                    {t("companyContent.discard")}
                  </Button>
                  <Button
                    loading={busy}
                    disabled={
                      !/^\d+\.\d+\.\d+$/.test(version) ||
                      !/^\d+\.\d+\.\d+$/.test(minimum)
                    }
                    onClick={() =>
                      draft &&
                      void mutate(async () => {
                        await api.save(draft, {
                          ...draft.catalog,
                          version,
                          min_app_version: minimum,
                        });
                        await load();
                        await loadDraft(draft.id);
                      }, t("companyContent.saved"))
                    }
                  >
                    {t("companyContent.saveVersion")}
                  </Button>
                </div>
              ) : (
                <Button
                  type="primary"
                  disabled={!draft || locked}
                  loading={busy}
                  onClick={() =>
                    draft &&
                    void mutate(async () =>
                      setPreview(await api.preview(draft.id)),
                    )
                  }
                >
                  {t("companyContent.preview")}
                </Button>
              )}
            </div>
          )}
          {loading ? (
            <Skeleton active paragraph={{ rows: 8 }} />
          ) : !draft ? (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={t("companyContent.noDrafts")}
            />
          ) : (
            <>
              <p className={styles.counts}>
                {t("companyContent.counts", {
                  skills: draft.catalog.skills.length,
                  packages: draft.catalog.packages.length,
                  experts: draft.catalog.experts.length,
                })}
              </p>
              <div className={styles.workspace}>
                {(!mobile || !selection) && (
                  <section
                    className={styles.list}
                    aria-label={t("companyContent.contentList")}
                  >
                    <Select
                      aria-label={t("companyContent.kind")}
                      className={styles.fullWidth}
                      value={kind}
                      disabled={locked}
                      onChange={(value) => {
                        setKind(value);
                        setSelection(null);
                      }}
                      options={["skills", "packages", "experts"].map(
                        (value) => ({
                          value,
                          label: t(`companyContent.${value}`),
                        }),
                      )}
                    />
                    <Input
                      prefix={<Search size={16} />}
                      aria-label={t("companyContent.search")}
                      placeholder={t("companyContent.search")}
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                      allowClear
                      className={styles.search}
                    />
                    {rows.length ? (
                      <div className={styles.rows}>
                        {rows.map((row) => (
                          <button
                            type="button"
                            key={row.id}
                            disabled={locked}
                            aria-pressed={selection?.id === row.id}
                            className={`${styles.item} ${
                              selection?.id === row.id ? styles.selected : ""
                            }`}
                            onClick={() => setSelection({ kind, id: row.id })}
                          >
                            <strong>{row.name}</strong>
                            <span>{row.description}</span>
                          </button>
                        ))}
                      </div>
                    ) : (
                      <Empty
                        image={Empty.PRESENTED_IMAGE_SIMPLE}
                        description={t("companyContent.noResults")}
                      />
                    )}
                  </section>
                )}
                {(!mobile || selection) && (
                  <section className={styles.detail}>
                    {mobile && selection && (
                      <Button
                        icon={<ArrowLeft size={16} />}
                        disabled={locked}
                        onClick={() => setSelection(null)}
                      >
                        {t("companyContent.back")}
                      </Button>
                    )}
                    {selection ? (
                      <ContentEditor
                        key={`${draft.id}:${draft.revision}:${selection.kind}:${selection.id}`}
                        draft={draft}
                        selection={selection}
                        onDirty={setDirty}
                        onSaved={async () => {
                          await load();
                          await loadDraft(draft.id);
                          setNotice(t("companyContent.saved"));
                        }}
                      />
                    ) : (
                      <Empty
                        image={Empty.PRESENTED_IMAGE_SIMPLE}
                        description={t("companyContent.choose")}
                      />
                    )}
                  </section>
                )}
              </div>
            </>
          )}
        </>
      )}
      {draft && preview && (
        <PublishPreview
          draft={draft}
          preview={preview}
          onClose={() => setPreview(null)}
          onPublished={async () => {
            await load();
            setTab("releases");
            setNotice(t("companyContent.published"));
          }}
        />
      )}
    </div>
  );
}
