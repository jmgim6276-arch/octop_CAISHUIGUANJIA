import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  Button,
  Empty,
  Form,
  Input,
  Popconfirm,
  Progress,
  Select,
  Skeleton,
  Tag,
  Upload,
} from "antd";
import { useTranslation } from "react-i18next";
import {
  programUpdatesApi as api,
  type ProgramRelease,
} from "../../api/modules/programUpdates";
import {
  companyAccountsApi,
  type CompanyAccount,
} from "../../api/modules/companyAccounts";
import { apiErrorMessage } from "../../utils/apiError";
import styles from "../CompanyContent/index.module.less";

export default function CompanyProgramPanel({
  onDirty,
}: {
  onDirty: (value: boolean) => void;
}) {
  const { t } = useTranslation();
  const [releases, setReleases] = useState<ProgramRelease[]>([]);
  const [accounts, setAccounts] = useState<CompanyAccount[]>([]);
  const [targets, setTargets] = useState<Record<string, string[]>>({});
  const [version, setVersion] = useState("");
  const [platform, setPlatform] = useState("windows-amd64");
  const [notes, setNotes] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [progress, setProgress] = useState(0);
  const abort = useRef<AbortController | null>(null);
  const load = useCallback(async () => {
    setError("");
    try {
      const [result, customers] = await Promise.all([
        api.overview(),
        companyAccountsApi.list(),
      ]);
      setReleases(result.releases);
      setAccounts(customers);
    } catch (err) {
      setError(apiErrorMessage(err, t("programUpdates.loadFailed"), t));
    } finally {
      setLoading(false);
    }
  }, [t]);
  useEffect(() => {
    void load();
  }, [load]);
  useEffect(() => {
    onDirty(Boolean(busy || file || version || notes));
    return () => onDirty(false);
  }, [busy, file, version, notes, onDirty]);
  useEffect(() => () => abort.current?.abort(), []);
  const upload = async () => {
    if (!file) return;
    setBusy(true);
    setError("");
    setNotice("");
    setProgress(0);
    abort.current = new AbortController();
    try {
      await api.upload(
        file,
        version.trim(),
        platform,
        notes.trim(),
        abort.current.signal,
        setProgress,
      );
      setFile(null);
      setVersion("");
      setNotes("");
      setNotice(t("programUpdates.uploaded"));
      await load();
    } catch (err) {
      setError(apiErrorMessage(err, t("programUpdates.uploadFailed"), t));
    } finally {
      setBusy(false);
      abort.current = null;
    }
  };
  const transition = async (
    release: ProgramRelease,
    action: "test" | "promote" | "withdraw",
  ) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api.transition(
        release.build,
        action,
        targets[release.build] || release.test_accounts,
      );
      await load();
    } catch (err) {
      setError(apiErrorMessage(err, t("programUpdates.publishFailed"), t));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className={styles.content}>
      <div className={styles.titleRow}>
        <div>
          <h1>{t("programUpdates.adminTitle")}</h1>
          <p className={styles.muted}>{t("programUpdates.adminDescription")}</p>
        </div>
        <Button onClick={() => void load()} disabled={busy}>
          {t("common.refresh")}
        </Button>
      </div>
      {error && (
        <Alert
          className={styles.notice}
          type="error"
          showIcon
          message={error}
        />
      )}
      {notice && (
        <Alert
          className={styles.notice}
          type="success"
          showIcon
          message={notice}
        />
      )}
      <Form layout="vertical" onFinish={() => void upload()}>
        <div className={styles.draftBar}>
          <Form.Item label={t("programUpdates.version")} required>
            <Input
              aria-label={t("programUpdates.version")}
              value={version}
              onChange={(event) => setVersion(event.target.value)}
              disabled={busy}
              maxLength={80}
            />
          </Form.Item>
          <Form.Item label={t("programUpdates.platform")}>
            <Select
              aria-label={t("programUpdates.platform")}
              value={platform}
              onChange={setPlatform}
              disabled={busy}
              options={[
                { value: "windows-amd64", label: "Windows x64" },
                { value: "windows-arm64", label: "Windows ARM64" },
              ]}
            />
          </Form.Item>
        </div>
        <Form.Item label={t("programUpdates.notes")} required>
          <Input.TextArea
            aria-label={t("programUpdates.notes")}
            value={notes}
            onChange={(event) => setNotes(event.target.value)}
            disabled={busy}
            maxLength={8000}
            autoSize={{ minRows: 3, maxRows: 8 }}
          />
        </Form.Item>
        <div className={styles.actions}>
          <Upload
            accept=".exe"
            maxCount={1}
            beforeUpload={(value) => {
              setFile(value);
              return false;
            }}
            fileList={
              file
                ? [{ uid: "installer", name: file.name, status: "done" }]
                : []
            }
            onRemove={() => {
              setFile(null);
            }}
            disabled={busy}
          >
            <Button disabled={busy}>
              {t("programUpdates.chooseInstaller")}
            </Button>
          </Upload>
          <Button
            type="primary"
            htmlType="submit"
            loading={busy}
            disabled={!file || !version.trim() || !notes.trim()}
          >
            {t("programUpdates.uploadTest")}
          </Button>
          {busy && abort.current && (
            <Button onClick={() => abort.current?.abort()}>
              {t("common.cancel")}
            </Button>
          )}
        </div>
        {busy && file && <Progress percent={progress} />}
      </Form>
      {loading ? (
        <Skeleton active />
      ) : releases.length === 0 ? (
        <Empty description={t("programUpdates.empty")} />
      ) : (
        <div className={styles.history}>
          {releases.map((release) => (
            <section className={styles.historyRow} key={release.build}>
              <div className={styles.releaseInfo}>
                <strong>{release.version}</strong>{" "}
                <Tag
                  color={
                    release.status === "stable"
                      ? "success"
                      : release.status === "test"
                      ? "processing"
                      : "default"
                  }
                >
                  {t(`programUpdates.${release.status}`)}
                </Tag>
                <span>{release.platform}</span>
                <p>{release.notes}</p>
              </div>
              <div className={styles.actions}>
                {release.status === "test" && (
                  <>
                    <Select
                      mode="multiple"
                      maxTagCount="responsive"
                      aria-label={t("programUpdates.pilots")}
                      placeholder={t("programUpdates.pilots")}
                      value={targets[release.build] || release.test_accounts}
                      onChange={(value) =>
                        setTargets((previous) => ({
                          ...previous,
                          [release.build]: value,
                        }))
                      }
                      disabled={busy}
                      className={styles.pilotSelect}
                      options={accounts.map((account) => ({
                        value: account.account_id,
                        label: account.name,
                      }))}
                    />
                    <Button
                      disabled={
                        busy ||
                        !(targets[release.build] || release.test_accounts)
                          .length
                      }
                      onClick={() => void transition(release, "test")}
                    >
                      {t("programUpdates.sendTest")}
                    </Button>
                  </>
                )}
                {release.status !== "stable" && (
                  <Popconfirm
                    title={t("programUpdates.confirmPublish", {
                      version: release.version,
                    })}
                    onConfirm={() => transition(release, "promote")}
                  >
                    <Button disabled={busy}>
                      {t("programUpdates.publish")}
                    </Button>
                  </Popconfirm>
                )}
                {release.status !== "withdrawn" && (
                  <Popconfirm
                    title={t("programUpdates.confirmWithdraw")}
                    onConfirm={() => transition(release, "withdraw")}
                  >
                    <Button disabled={busy}>
                      {t("programUpdates.withdraw")}
                    </Button>
                  </Popconfirm>
                )}
              </div>
            </section>
          ))}
        </div>
      )}
    </div>
  );
}
