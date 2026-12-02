import { useEffect, useState } from "react";
import { Alert, Button, Form, Input, Select, Skeleton, Tabs } from "antd";
import { useTranslation } from "react-i18next";
import {
  companyContentApi as api,
  type ContentDetail,
  type ContentExpert,
  type ContentText,
} from "../../api/modules/companyContent";
import { contentError } from "./contentError";
import styles from "./index.module.less";

export interface Selection {
  kind: "skills" | "packages" | "experts";
  id: string;
}
export default function ContentEditor({
  draft,
  selection,
  onSaved,
  onDirty,
}: {
  draft: ContentDetail;
  selection: Selection;
  onSaved: () => Promise<void>;
  onDirty: (dirty: boolean) => void;
}) {
  const { t } = useTranslation();
  const item = draft.catalog[selection.kind].find(
    (row) => row.id === selection.id,
  )!;
  const expert =
    selection.kind === "experts"
      ? draft.catalog.experts.find((e) => e.id === selection.id)
      : undefined;
  const [form] = Form.useForm();
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [tab, setTab] = useState("fields");
  const [file, setFile] = useState<ContentText | null>(null);
  const [text, setText] = useState("");
  const [fileLoading, setFileLoading] = useState(false);
  const [filePath, setFilePath] = useState("");
  const [fileRetry, setFileRetry] = useState(0);
  const editable = Object.keys(draft.catalog.files)
    .filter((p) => {
      const belongs =
        selection.kind === "skills"
          ? p.startsWith(`skills/${item.id}/`)
          : expert?.assets.some((a) => a.source === p);
      return (
        belongs &&
        /\.(md|txt|py|js|ts|json|yaml|yml|csv)$/i.test(p) &&
        !p.endsWith("/manifest.json") &&
        draft.catalog.files[p].size <= 1_000_000
      );
    })
    .sort(
      (a, b) =>
        Number(b.endsWith("/SKILL.md")) - Number(a.endsWith("/SKILL.md")) ||
        a.localeCompare(b),
    );
  useEffect(() => {
    onDirty(dirty || busy);
  }, [dirty, busy, onDirty]);
  useEffect(() => {
    if (!filePath) return;
    let active = true;
    setFileLoading(true);
    setError("");
    setFile(null);
    api
      .file(draft.id, filePath)
      .then((value) => {
        if (active) {
          setFile(value);
          setText(value.text);
        }
      })
      .catch((err) => {
        if (active)
          setError(contentError(err, t("companyContent.fileFailed"), t));
      })
      .finally(() => {
        if (active) setFileLoading(false);
      });
    return () => {
      active = false;
    };
  }, [draft.id, draft.revision, filePath, fileRetry, t]);
  const save = async () => {
    setBusy(true);
    setError("");
    try {
      if (tab === "source" && file)
        await api.saveFile(draft.id, { ...file, text });
      else {
        const fields = await form.validateFields();
        if (expert)
          await api.saveExpert(draft, {
            ...expert,
            ...fields,
          } as ContentExpert);
        else {
          const catalog = {
            ...draft.catalog,
            [selection.kind]: draft.catalog[selection.kind].map((row) =>
              row.id === item.id ? { ...row, ...fields } : row,
            ),
          };
          await api.save(draft, catalog);
        }
      }
      setDirty(false);
      await onSaved();
    } catch (err) {
      if (!(err && typeof err === "object" && "errorFields" in err))
        setError(contentError(err, t("companyContent.saveFailed"), t));
    } finally {
      setBusy(false);
    }
  };
  const discard = () => {
    form.resetFields();
    setText(file?.text || "");
    setDirty(false);
  };
  return (
    <div className={styles.editor}>
      <h2>{item.name}</h2>
      <Tabs
        activeKey={tab}
        onChange={(value) => {
          setTab(value);
          if (value === "source" && !filePath) setFilePath(editable[0] || "");
        }}
        items={[
          {
            key: "fields",
            label: t("companyContent.details"),
            disabled: dirty || busy,
          },
          ...(editable.length
            ? [
                {
                  key: "source",
                  label: t("companyContent.source"),
                  disabled: dirty || busy,
                },
              ]
            : []),
        ]}
      />
      {error && (
        <Alert
          type="error"
          showIcon
          message={error}
          className={styles.notice}
          action={
            tab === "source" && !file ? (
              <Button onClick={() => setFileRetry((value) => value + 1)}>
                {t("companyContent.retry")}
              </Button>
            ) : undefined
          }
        />
      )}
      {tab === "fields" ? (
        <Form
          form={form}
          layout="vertical"
          initialValues={item}
          onValuesChange={() => setDirty(true)}
          disabled={busy}
        >
          <Form.Item
            name="name"
            label={t("companyContent.name")}
            rules={[{ required: true, whitespace: true, max: 160 }]}
          >
            <Input maxLength={160} />
          </Form.Item>
          <Form.Item name="description" label={t("companyContent.description")}>
            <Input.TextArea
              autoSize={{ minRows: 3, maxRows: 6 }}
              maxLength={4000}
            />
          </Form.Item>
          {expert && (
            <>
              <Form.Item name="icon_name" label={t("companyContent.icon")}>
                <Select
                  options={Array.from(
                    new Set([
                      expert.icon_name,
                      "globe",
                      "globe-white",
                      "globe-sand",
                    ]),
                  ).map((value) => ({
                    value,
                    label: ["globe", "globe-white", "globe-sand"].includes(
                      value,
                    )
                      ? t(`companyContent.icon_${value}`)
                      : value,
                  }))}
                />
              </Form.Item>
              <Form.Item name="packages" label={t("companyContent.packages")}>
                <Select
                  mode="multiple"
                  optionFilterProp="label"
                  options={draft.catalog.packages.map((p) => ({
                    value: p.id,
                    label: p.name,
                  }))}
                />
              </Form.Item>
            </>
          )}
          {selection.kind !== "skills" && (
            <Form.Item
              name="skills"
              label={t(
                expert ? "companyContent.extraSkills" : "companyContent.skills",
              )}
              rules={expert ? [] : [{ required: true, type: "array", min: 1 }]}
            >
              <Select
                mode="multiple"
                optionFilterProp="label"
                options={draft.catalog.skills.map((s) => ({
                  value: s.id,
                  label: s.name,
                }))}
              />
            </Form.Item>
          )}
        </Form>
      ) : (
        <>
          <label className={styles.fieldLabel} htmlFor="content-source-file">
            {t("companyContent.resource")}
          </label>
          <Select
            id="content-source-file"
            value={filePath || undefined}
            onChange={setFilePath}
            disabled={dirty || busy}
            className={styles.fullWidth}
            options={editable.map((p) => ({
              value: p,
              label: p.split("/").slice(2).join("/") || p,
            }))}
          />
          {fileLoading ? (
            <Skeleton active paragraph={{ rows: 8 }} />
          ) : (
            file && (
              <Input.TextArea
                className={styles.source}
                rows={16}
                aria-label={t("companyContent.sourceText")}
                value={text}
                onChange={(e) => {
                  setText(e.target.value);
                  setDirty(e.target.value !== file.text);
                }}
                disabled={busy}
                spellCheck={false}
              />
            )
          )}
        </>
      )}
      <div className={styles.editorActions}>
        <span role="status">
          {t(dirty ? "companyContent.unsaved" : "companyContent.saved")}
        </span>
        <Button onClick={discard} disabled={!dirty || busy}>
          {t("companyContent.discard")}
        </Button>
        <Button
          type="primary"
          loading={busy}
          disabled={!dirty || fileLoading}
          onClick={() => void save()}
        >
          {t("companyContent.save")}
        </Button>
      </div>
    </div>
  );
}
