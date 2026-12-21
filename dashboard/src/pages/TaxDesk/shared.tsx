import { useEffect, useState } from "react";
import { Button, Modal, Select, Input, Alert } from "antd";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { request } from "../../api/request";
import { selectCustomer } from "../Customers/selection";
import { isRemoteShadowAgent } from "../../utils/remoteExpert";
import styles from "./index.module.less";

type Expert = {
  agent_id: string;
  name: string;
  is_shared?: boolean;
  is_owner?: boolean;
  bridge?: boolean;
};

export function Ask({ summary }: { summary: string }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [people, setPeople] = useState<Expert[]>([]);
  const [id, setId] = useState<string>();
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const [text, setText] = useState("");
  useEffect(() => {
    if (!open) return;
    let active = true;
    setLoading(true);
    setFailed(false);
    request<Expert[]>("/agents")
      .then((items) => {
        if (!active) return;
        setPeople(
          items.filter(
            (a) =>
              a.agent_id &&
              !isRemoteShadowAgent(a) &&
              !a.is_shared &&
              a.is_owner !== false,
          ),
        );
      })
      .catch(() => {
        if (active) setFailed(true);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [open]);
  return (
    <>
      <Button
        onClick={() => {
          setText(summary);
          setId(undefined);
          setOpen(true);
        }}
      >
        {t("taxDesk.ask")}
      </Button>
      <Modal
        title={t("taxDesk.ask")}
        open={open}
        onCancel={() => setOpen(false)}
        okText={t("taxDesk.draft")}
        okButtonProps={{ disabled: !id || !text.trim() || loading || failed }}
        onOk={() => {
          if (!id) return;
          selectCustomer(id, "__empty__", null);
          navigate("/chat/" + encodeURIComponent(id), {
            state: { prefillInput: text },
          });
        }}
      >
        <p className={styles.hint}>{t("taxDesk.shareHint")}</p>
        {failed && <Alert type="error" message={t("taxDesk.loadError")} />}
        <Select
          style={{ width: "100%", marginBottom: 12 }}
          aria-label={t("taxDesk.chooseExpert")}
          placeholder={t("taxDesk.chooseExpert")}
          loading={loading}
          value={id}
          onChange={setId}
          options={people.map((a) => ({
            value: a.agent_id,
            label: a.name,
          }))}
        />
        <Input.TextArea
          rows={7}
          aria-label={t("taxDesk.summary")}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      </Modal>
    </>
  );
}

export function download(data: Blob, name: string) {
  const url = URL.createObjectURL(data);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 30000);
}
export const root = "/tax-desk";
export const money = (n: number) =>
  n.toLocaleString("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
