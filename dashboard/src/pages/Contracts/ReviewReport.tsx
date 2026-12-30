import { useEffect, useState } from "react";
import { Alert, Button, Modal } from "antd";
import { useTranslation } from "react-i18next";
import { saveBlobAsFile } from "../../utils/saveBlobAsFile";
import r from "./Review.module.less";

interface Props {
  blob: Blob;
  audience: "report" | "counterparty";
  close: () => void;
  busy: boolean;
  error: string;
  run: (task: () => Promise<void>) => Promise<void>;
}

export default function ReviewReport({
  blob,
  audience,
  close,
  busy,
  error,
  run,
}: Props) {
  const { t } = useTranslation(undefined, { keyPrefix: "contracts" });
  const [link, setLink] = useState("");
  const title = t(audience === "report" ? "rvReport" : "rvExternal");
  useEffect(() => {
    const url = URL.createObjectURL(blob);
    setLink(url);
    return () => URL.revokeObjectURL(url);
  }, [blob]);
  function save() {
    void run(async () => {
      await saveBlobAsFile(blob, title + ".html");
      close();
    });
  }
  return (
    <Modal
      open
      title={title}
      width={880}
      onCancel={close}
      footer={[
        <Button key="close" onClick={close}>
          {t("cancel")}
        </Button>,
        <Button
          key="preview"
          disabled={!link}
          href={link}
          target="_blank"
          rel="noopener noreferrer"
        >
          {t("rvOpenPreview")}
        </Button>,
        <Button key="save" type="primary" loading={busy} onClick={save}>
          {t("rvSaveReport")}
        </Button>,
      ]}
    >
      {error && <Alert type="error" message={error} />}
      {audience === "counterparty" && (
        <Alert type="info" message={t("rvExternalHint")} />
      )}
      {link && (
        <iframe
          title={title}
          sandbox=""
          referrerPolicy="no-referrer"
          className={r.preview}
          src={link}
        />
      )}
    </Modal>
  );
}
