import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  Button,
  Empty,
  Form,
  Input,
  Popconfirm,
  Select,
  Skeleton,
  Switch,
  Tabs,
  Tag,
} from "antd";
import { useTranslation } from "react-i18next";
import {
  companyModelsApi as api,
  type KeyDraft,
  type ModelCatalog,
  type ModelOverview,
} from "../../api/modules/companyModels";
import { apiErrorMessage } from "../../utils/apiError";
import { useServerTimezone } from "../../hooks/useServerTimezone";
import { formatServerDateTime } from "../../utils/formatMessageTime";
import styles from "./index.module.less";
import CustomerGrant from "./CustomerGrant";

export default function CompanyModelsPanel({
  onDirty,
}: {
  onDirty: (dirty: boolean) => void;
}) {
  const { t } = useTranslation();
  const zone = useServerTimezone();
  const [data, setData] = useState<ModelOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState(false);
  const [grantDirty, setGrantDirty] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [keyForm] = Form.useForm<KeyDraft>();
  const [catalogForm] = Form.useForm<ModelCatalog>();
  const models = Form.useWatch("models", catalogForm) || [];
  const enabledModels = models
    .filter(
      (model: ModelCatalog["models"][number]) => model?.enabled && model.id,
    )
    .map((model: ModelCatalog["models"][number]) => ({
      value: model.id,
      label: model.name || model.id,
    }));
  const load = useCallback(async () => {
    try {
      setData(await api.overview());
    } catch (err) {
      setError(apiErrorMessage(err, t("companyModels.loadFailed"), t));
    } finally {
      setLoading(false);
    }
  }, [t]);
  useEffect(() => {
    void load();
  }, [load]);
  useEffect(() => {
    onDirty(dirty || busy || grantDirty);
    return () => onDirty(false);
  }, [dirty, busy, grantDirty, onDirty]);
  const mutate = async (work: () => Promise<unknown>, after?: () => void) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await work();
      after?.();
      setNotice(t("companyModels.saved"));
      await load();
    } catch (err) {
      setError(apiErrorMessage(err, t("companyModels.saveFailed"), t));
    } finally {
      setBusy(false);
    }
  };
  const closeKey = () => {
    keyForm.resetFields();
    setAdding(false);
    setDirty(false);
  };
  const editCatalog = () => {
    catalogForm.setFieldsValue(
      data?.catalog
        ? { ...data.catalog, version: "" }
        : {
            version: "",
            default_model: "",
            models: [
              {
                id: "",
                name: "",
                enabled: true,
                replacement: null,
                input: ["text"],
              },
            ],
          },
    );
    setEditing(true);
  };
  const required = [
    { required: true, whitespace: true, message: t("companyModels.required") },
  ];
  return (
    <div className={styles.panel}>
      <div className={styles.heading}>
        <div>
          <h1>{t("companyModels.title")}</h1>
          <p>{t("companyModels.hint")}</p>
        </div>
        <Button
          disabled={busy || dirty}
          onClick={() => {
            setError("");
            void load();
          }}
        >
          {t("companyModels.refresh")}
        </Button>
      </div>
      {error && <Alert showIcon type="error" message={error} />}
      {notice && <Alert showIcon type="success" message={notice} />}
      {busy && <p role="status">{t("companyModels.validating")}</p>}
      {loading ? (
        <Skeleton active />
      ) : !data ? (
        <Empty description={t("companyModels.loadFailed")} />
      ) : (
        <Tabs
          items={[
            {
              key: "keys",
              label: t("companyModels.keys"),
              disabled: editing || busy || grantDirty,
              children: (
                <>
                  <div className={styles.toolbar}>
                    <p>{t("companyModels.keyHint")}</p>
                    <Button
                      type="primary"
                      disabled={adding || busy}
                      onClick={() => setAdding(true)}
                    >
                      {t("companyModels.addKey")}
                    </Button>
                  </div>
                  {adding && (
                    <Form
                      form={keyForm}
                      layout="vertical"
                      disabled={busy}
                      initialValues={{ region: "cn-beijing", description: "" }}
                      onValuesChange={() => setDirty(true)}
                      onFinish={(values) =>
                        void mutate(() => api.addKey(values), closeKey)
                      }
                      className={styles.editor}
                    >
                      <div className={styles.fields}>
                        <Form.Item
                          name="key_id"
                          label={t("companyModels.keyId")}
                          rules={required}
                        >
                          <Input autoComplete="off" />
                        </Form.Item>
                        <Form.Item
                          name="workspace"
                          label={t("companyModels.workspace")}
                          rules={required}
                        >
                          <Input autoComplete="off" />
                        </Form.Item>
                        <Form.Item
                          name="region"
                          label={t("companyModels.region")}
                          rules={[{ required: true }]}
                        >
                          <Select
                            options={[
                              "cn-beijing",
                              "ap-southeast-1",
                              "us-east-1",
                              "cn-hongkong",
                            ].map((value) => ({
                              value,
                              label: t(`companyModels.regions.${value}`),
                            }))}
                          />
                        </Form.Item>
                        <Form.Item
                          name="description"
                          label={t("companyModels.remark")}
                        >
                          <Input maxLength={300} />
                        </Form.Item>
                      </div>
                      <Form.Item
                        name="api_key"
                        label="API Key"
                        rules={required}
                        extra={t("companyModels.secretHint")}
                      >
                        <Input.Password autoComplete="new-password" />
                      </Form.Item>
                      <div className={styles.actions}>
                        <Button htmlType="submit" type="primary" loading={busy}>
                          {t("companyModels.validateSave")}
                        </Button>
                        <Button onClick={closeKey}>
                          {t("companyModels.cancel")}
                        </Button>
                      </div>
                    </Form>
                  )}
                  {data.keys.length === 0 ? (
                    <Empty description={t("companyModels.noKeys")} />
                  ) : (
                    <ul className={styles.rows}>
                      {data.keys.map((key) => (
                        <li key={key.key_id}>
                          <div>
                            <strong>{key.description || key.key_id}</strong>
                            <p>
                              {t("companyModels.keyId")}: {key.key_id} ·{" "}
                              {key.workspace}
                            </p>
                            <p>
                              {key.account_id
                                ? t("companyModels.bound", {
                                    account: key.account_id,
                                  })
                                : t("companyModels.unbound")}
                            </p>
                          </div>
                          <div className={styles.actions}>
                            <Tag>
                              {t(
                                key.enabled
                                  ? "companyModels.enabled"
                                  : "companyModels.disabled",
                              )}
                            </Tag>
                            <Popconfirm
                              title={t(
                                key.enabled
                                  ? "companyModels.disableConfirm"
                                  : "companyModels.enableConfirm",
                              )}
                              onConfirm={() =>
                                mutate(() =>
                                  api.setKeyEnabled(key.key_id, !key.enabled),
                                )
                              }
                            >
                              <Button
                                disabled={busy || dirty}
                                danger={Boolean(key.enabled)}
                              >
                                {t(
                                  key.enabled
                                    ? "companyModels.disable"
                                    : "companyModels.enable",
                                )}
                              </Button>
                            </Popconfirm>
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                </>
              ),
            },
            {
              key: "catalog",
              label: t("companyModels.catalog"),
              disabled: adding || busy || grantDirty,
              children: (
                <>
                  <div className={styles.toolbar}>
                    <p>
                      {data.catalog
                        ? t("companyModels.current", {
                            version: data.catalog.version,
                            model: data.catalog.default_model,
                          })
                        : t("companyModels.noCatalog")}
                    </p>
                    <Button
                      type="primary"
                      disabled={editing || busy}
                      onClick={editCatalog}
                    >
                      {t("companyModels.editCatalog")}
                    </Button>
                  </div>
                  {editing ? (
                    <Form
                      form={catalogForm}
                      layout="vertical"
                      disabled={busy}
                      onValuesChange={() => setDirty(true)}
                      className={styles.editor}
                      onFinish={(values) =>
                        void mutate(
                          () => api.publish(values),
                          () => {
                            setEditing(false);
                            setDirty(false);
                            catalogForm.resetFields();
                          },
                        )
                      }
                    >
                      <div className={styles.fields}>
                        <Form.Item
                          name="version"
                          label={t("companyModels.version")}
                          rules={required}
                        >
                          <Input maxLength={80} />
                        </Form.Item>
                        <Form.Item
                          name="default_model"
                          label={t("companyModels.default")}
                          rules={required}
                        >
                          <Select options={enabledModels} />
                        </Form.Item>
                      </div>
                      <Form.List
                        name="models"
                        rules={[
                          {
                            validator: async (_, value) => {
                              if (!value?.length)
                                throw new Error(
                                  t("companyModels.modelRequired"),
                                );
                            },
                          },
                        ]}
                      >
                        {(fields, { add, remove }, { errors }) => (
                          <>
                            {fields.map((field) => (
                              <fieldset
                                key={field.key}
                                className={styles.model}
                              >
                                <legend>
                                  {t("companyModels.modelNumber", {
                                    count: field.name + 1,
                                  })}
                                </legend>
                                <div className={styles.fields}>
                                  <Form.Item
                                    name={[field.name, "id"]}
                                    label={t("companyModels.modelId")}
                                    rules={required}
                                  >
                                    <Input />
                                  </Form.Item>
                                  <Form.Item
                                    name={[field.name, "name"]}
                                    label={t("companyModels.modelName")}
                                    rules={required}
                                  >
                                    <Input />
                                  </Form.Item>
                                  <Form.Item
                                    name={[field.name, "input"]}
                                    label={t("companyModels.input")}
                                    rules={[{ required: true }]}
                                  >
                                    <Select
                                      mode="multiple"
                                      options={[
                                        {
                                          value: "text",
                                          label: t("companyModels.text"),
                                        },
                                        {
                                          value: "image",
                                          label: t("companyModels.image"),
                                        },
                                      ]}
                                    />
                                  </Form.Item>
                                  <Form.Item
                                    name={[field.name, "replacement"]}
                                    label={t("companyModels.replacement")}
                                  >
                                    <Select
                                      allowClear
                                      options={enabledModels.filter(
                                        (model: { value: string }) =>
                                          model.value !==
                                          models[field.name]?.id,
                                      )}
                                    />
                                  </Form.Item>
                                </div>
                                <div className={styles.actions}>
                                  <Form.Item
                                    name={[field.name, "enabled"]}
                                    label={t("companyModels.enabled")}
                                    valuePropName="checked"
                                  >
                                    <Switch />
                                  </Form.Item>
                                  <Button
                                    danger
                                    onClick={() => {
                                      remove(field.name);
                                      setDirty(true);
                                    }}
                                  >
                                    {t("companyModels.remove")}
                                  </Button>
                                </div>
                              </fieldset>
                            ))}
                            <Form.ErrorList errors={errors} />
                            <Button
                              disabled={fields.length >= 30}
                              onClick={() => {
                                add({
                                  id: "",
                                  name: "",
                                  enabled: true,
                                  replacement: null,
                                  input: ["text"],
                                });
                                setDirty(true);
                              }}
                            >
                              {t("companyModels.addModel")}
                            </Button>
                          </>
                        )}
                      </Form.List>
                      <p>{t("companyModels.publishHint")}</p>
                      <div className={styles.actions}>
                        <Button type="primary" htmlType="submit" loading={busy}>
                          {t("companyModels.publish")}
                        </Button>
                        <Button
                          onClick={() => {
                            setEditing(false);
                            setDirty(false);
                            catalogForm.resetFields();
                          }}
                        >
                          {t("companyModels.cancel")}
                        </Button>
                      </div>
                    </Form>
                  ) : (
                    <ul className={styles.rows}>
                      {data.catalog?.models.map((model) => (
                        <li key={model.id}>
                          <div>
                            <strong>{model.name}</strong>
                            <p>{model.id}</p>
                            {model.replacement && (
                              <p>
                                {t("companyModels.replacement")}:{" "}
                                {model.replacement}
                              </p>
                            )}
                          </div>
                          <Tag>
                            {t(
                              model.enabled
                                ? "companyModels.enabled"
                                : "companyModels.disabled",
                            )}
                          </Tag>
                        </li>
                      ))}
                    </ul>
                  )}
                  <h2>{t("companyModels.history")}</h2>
                  <ul className={styles.rows}>
                    {data.releases.map((release) => (
                      <li key={release.version}>
                        <div>
                          <strong>{release.version}</strong>
                          <p>
                            {formatServerDateTime(release.validated_at, zone)}
                          </p>
                        </div>
                        <Popconfirm
                          title={t("companyModels.restoreConfirm")}
                          onConfirm={() =>
                            mutate(() => api.restore(release.version))
                          }
                        >
                          <Button
                            disabled={
                              busy ||
                              editing ||
                              release.version === data.catalog?.version
                            }
                          >
                            {t("companyModels.restore")}
                          </Button>
                        </Popconfirm>
                      </li>
                    ))}
                  </ul>
                </>
              ),
            },
            {
              key: "customers",
              label: t("companyModels.grants"),
              disabled: adding || editing || busy,
              children: <CustomerGrant onDirty={setGrantDirty} />,
            },
          ]}
        />
      )}
    </div>
  );
}
