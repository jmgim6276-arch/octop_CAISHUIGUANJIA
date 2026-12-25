import {
  lazy,
  Suspense,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { Alert, Button, Flex, Modal, Select, Spin, Typography } from "antd";
import { useTranslation } from "react-i18next";
import {
  connectorsApi,
  type ConnectorCatalogEntry,
  type ConnectorInstance,
} from "../../../api/modules/connectors";
import { ConnectorLogo } from "../../Agent/Connectors/connectorDefs";
import { notifyConnectorsChanged } from "../../Agent/Connectors/customMcpUtils";

const ConnectorConfigDrawer = lazy(() =>
  import("../../Agent/Connectors").then((m) => ({
    default: m.ConnectorConfigDrawer,
  })),
);

type Props = {
  kinds: string[];
  ownerId: number;
  attachments: string[];
  uploading: boolean;
  onUpload: () => void;
  onCancel: () => void;
  onContinue: (servers: string[]) => void;
};

type Catalog = { entries: ConnectorCatalogEntry[]; rows: ConnectorInstance[] };

const usable = (row: ConnectorInstance, owner: number) =>
  row.status === "active" &&
  row.has_credentials &&
  !!row.mcp_server_name &&
  (row.owner_user_id === owner || row.shared);

function options(rows: ConnectorInstance[], kind: string, owner: number) {
  return rows.filter((row) => row.kind === kind && usable(row, owner));
}

export default function ConnectorRequest(props: Props) {
  const { kinds, ownerId, attachments, uploading, onCancel, onUpload } = props;
  const { t } = useTranslation();
  const [catalog, setCatalog] = useState<Catalog>();
  const [retry, setRetry] = useState(0);
  const [choice, setChoice] = useState<Record<string, string>>({});
  const [failure, setFailure] = useState("");
  const [checking, setChecking] = useState(false);
  const [editor, setEditor] = useState<{
    entry: ConnectorCatalogEntry;
    instance: ConnectorInstance | null;
  }>();
  const alive = useRef(false);
  const send = useRef(props.onContinue);
  useLayoutEffect(() => {
    send.current = props.onContinue;
  });
  useLayoutEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    setFailure("");
    setCatalog(undefined);
    setChoice({});
    void Promise.all([connectorsApi.catalog(), connectorsApi.listInstances()])
      .then(([entries, rows]) => {
        if (!cancelled) setCatalog({ entries, rows });
      })
      .catch(() => {
        if (!cancelled) setFailure("load");
      });
    return () => {
      cancelled = true;
    };
  }, [retry]);

  const requests = kinds.map((kind) => {
    const entry = catalog?.entries.find(
      (e) => e.kind === kind && e.phase === "available",
    );
    const accounts = options(catalog?.rows ?? [], kind, ownerId);
    const selected =
      accounts.length === 1
        ? accounts[0]
        : accounts.find((r) => r.instance_id === choice[kind]);
    const owned =
      catalog?.rows.filter(
        (r) => r.kind === kind && r.owner_user_id === ownerId,
      ) ?? [];
    const editable =
      selected ??
      owned.find((r) => r.status === "active" && !r.has_credentials);
    const disabled =
      !accounts.length && !editable && owned.some((r) => r.status !== "active");
    return { entry, kind, accounts, selected, editable, disabled };
  });

  const confirm = async () => {
    if (checking || uploading) return;
    setChecking(true);
    setFailure("");
    try {
      // Resolve again after OAuth and immediately before dispatch. A stale
      // selection or a revoked share is not a reason to pick another account.
      const rows = await connectorsApi.listInstances();
      if (!alive.current) return;
      const servers: string[] = [];
      for (const { entry, kind, selected } of requests) {
        const row = options(rows, kind, ownerId).find(
          (r) =>
            r.instance_id === selected?.instance_id &&
            r.owner_user_id === selected.owner_user_id &&
            r.mcp_server_name === selected.mcp_server_name,
        );
        if (!entry || !row) {
          setFailure(t("chat.connectTask.changed"));
          return;
        }
        // The test endpoint requires management rights. A shared connector
        // stays under its owner's control and is never probed or edited here.
        if (row.owner_user_id === ownerId && row.can_manage) {
          const result = await connectorsApi.testInstance(row.instance_id);
          if (!alive.current) return;
          if (!result.ok) {
            setFailure(t("chat.connectTask.notReady", { name: entry.name }));
            return;
          }
        }
        servers.push(row.mcp_server_name);
      }
      if (alive.current) send.current(servers);
    } catch {
      if (alive.current) setFailure(t("chat.connectTask.checkFailed"));
    } finally {
      if (alive.current) setChecking(false);
    }
  };

  return (
    <>
      <Modal
        title={t("chat.connectTask.title")}
        open={!editor}
        onCancel={onCancel}
        width={480}
        footer={null}
        maskClosable={false}
      >
        <Flex vertical gap={14}>
          <Typography.Text type="secondary">
            {t("chat.connectTask.hint")}
          </Typography.Text>
          {!catalog && !failure && <Spin />}
          {catalog &&
            requests.map(
              ({ entry, kind, accounts, selected, editable, disabled }) => {
                const canEdit =
                  !editable ||
                  (editable.owner_user_id === ownerId && editable.can_manage);
                return (
                  <Flex key={kind} gap={10} align="center" wrap>
                    <ConnectorLogo kind={kind} size={24} />
                    <Flex
                      vertical
                      gap={4}
                      style={{ minWidth: 0, flex: "1 1 170px" }}
                    >
                      <Typography.Text strong>
                        {entry?.name ?? kind}
                      </Typography.Text>
                      {!entry || disabled ? (
                        <Typography.Text type="secondary">
                          {t(
                            disabled
                              ? "chat.connectTask.disabled"
                              : "chat.connectTask.unavailable",
                          )}
                        </Typography.Text>
                      ) : accounts.length > 0 ? (
                        <Select
                          aria-label={entry.name}
                          placeholder={t("chat.connectTask.choose")}
                          disabled={checking || accounts.length === 1}
                          value={selected?.instance_id}
                          onChange={(value) => {
                            setChoice((prev) => ({ ...prev, [kind]: value }));
                            setFailure("");
                          }}
                          options={accounts.map((r) => ({
                            value: r.instance_id,
                            label:
                              r.owner_user_id === ownerId
                                ? r.display_name
                                : t("chat.connectTask.shared", {
                                    name: r.display_name,
                                    owner:
                                      r.owner_display_name ||
                                      r.owner_username ||
                                      String(r.owner_user_id),
                                  }),
                          }))}
                        />
                      ) : (
                        <Typography.Text type="secondary">
                          {t("chat.connectTask.required")}
                        </Typography.Text>
                      )}
                    </Flex>
                    {entry &&
                      !disabled &&
                      canEdit &&
                      (!accounts.length || (selected && failure)) && (
                        <Button
                          disabled={checking}
                          type={failure ? "default" : "primary"}
                          onClick={() =>
                            setEditor({ entry, instance: editable ?? null })
                          }
                        >
                          {t(
                            editable
                              ? "chat.connectTask.reconnect"
                              : "chat.connectTask.connect",
                          )}
                        </Button>
                      )}
                  </Flex>
                );
              },
            )}
          {failure && (
            <Alert
              type="warning"
              showIcon
              message={
                failure === "load" ? t("chat.connectTask.loadFailed") : failure
              }
              action={
                <Button
                  size="small"
                  disabled={checking}
                  onClick={() => setRetry((n) => n + 1)}
                >
                  {t("common.retry")}
                </Button>
              }
            />
          )}
          {attachments.length > 0 && (
            <Typography.Text ellipsis={{ tooltip: true }}>
              {attachments.join("、")}
            </Typography.Text>
          )}
          <Flex gap={8} justify="end" wrap>
            <Button type="text" onClick={onCancel}>
              {t("common.cancel")}
            </Button>
            <Button
              loading={uploading}
              disabled={checking}
              onClick={() =>
                attachments.length ? send.current([]) : onUpload()
              }
            >
              {t(
                attachments.length
                  ? "chat.connectTask.filesOnly"
                  : "chat.connectTask.upload",
              )}
            </Button>
            {catalog && requests.every((r) => r.entry && r.selected) && (
              <Button
                type="primary"
                loading={checking}
                disabled={uploading}
                onClick={() => void confirm()}
              >
                {t("chat.connectTask.continue")}
              </Button>
            )}
          </Flex>
        </Flex>
      </Modal>
      {editor && (
        <Suspense fallback={<Spin fullscreen />}>
          <ConnectorConfigDrawer
            fromChat
            open
            entry={editor.entry}
            instance={editor.instance}
            onClose={() => setEditor(undefined)}
            onSaved={(created) => {
              // CLI connectors may have a second, interactive sign-in step.
              if (created) setEditor({ ...editor, instance: created });
              notifyConnectorsChanged();
              setRetry((n) => n + 1);
            }}
          />
        </Suspense>
      )}
    </>
  );
}
