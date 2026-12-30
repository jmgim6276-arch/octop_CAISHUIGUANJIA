import { useEffect, useRef, useState } from "react";
import { Button, Input, Select, Tooltip } from "antd";
import type { TextAreaRef } from "antd/es/input/TextArea";
import { ArrowUp, FileText, Paperclip, X } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { setPendingPrefillText } from "../Chat/hooks/chatStore";
import {
  contractsApi,
  type ContractTurn,
  type ContractDialog,
  type ContractOptions,
} from "../../api/modules/contracts";
import ScanOptions from "./ScanOptions";
import s from "./index.module.less";

const shortcuts = [
  ["draftChip", "draftPrompt"],
  ["reviewChip", "reviewPrompt"],
  ["templatesChip", "templatesPrompt"],
];
function greeting() {
  const hour = new Date().getHours();
  if (hour < 5 || hour >= 23) return "night";
  if (hour < 9) return "early";
  if (hour < 12) return "morning";
  if (hour < 14) return "noon";
  return hour < 18 ? "afternoon" : "evening";
}

interface Props {
  options: ContractOptions;
  setOptions: (options: ContractOptions) => void;
  clients: { value: string; label: string }[];
  clientError: boolean;
  busy: boolean;
  onError: (reason: string) => void;
  create: (options: ContractOptions, file?: File) => Promise<void>;
  dialog?: ContractDialog;
  remember: (dialog: ContractDialog) => void;
  run: (action: () => Promise<void>) => Promise<void>;
  viewReview: (id: string) => void;
}

// This is a local intake flow. Never queue a model request or forward an attachment to chat.
export default function Entry({
  options,
  setOptions,
  clients,
  clientError,
  busy,
  onError,
  create,
  dialog,
  remember,
  run,
  viewReview,
}: Props) {
  const { t } = useTranslation(undefined, { keyPrefix: "contracts" });
  const navigate = useNavigate();
  const [draft, setDraft] = useState("");
  const [chosen, setChosen] = useState<File>();
  const turns = dialog?.turns ?? [];
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const composer = useRef<TextAreaRef>(null);
  const thread = useRef<HTMLDivElement>(null);
  const last = turns[turns.length - 1];
  const client = clients.find((c) => c.value === options.customer_id);
  useEffect(() => {
    if (thread.current) thread.current.scrollTop = thread.current.scrollHeight;
  }, [dialog, chosen]);

  function pick(files: FileList | null) {
    setDragging(false);
    if (!files?.length || busy) return;
    if (dialog?.record_id) return onError("newFileDialog");
    setChosen(undefined);
    const file = files[0];
    if (files.length !== 1 || !file.name.toLowerCase().endsWith(".docx"))
      return onError("unsupported_type");
    if (file.size > 20 * 1024 * 1024) return onError("file_too_large");
    if (!file.size) return onError("invalid_docx");
    onError("");
    setChosen(file);
    composer.current?.focus();
  }

  function send() {
    if (busy || (!draft.trim() && !chosen)) return;
    const text = draft.trim() || t("reviewPrompt");
    const other = /起草|拟写|草拟|范本|模板|draft|template/i.test(text);
    const review =
      /审查|查合同|审阅|审核|检查|预扫|审合同|看合同|核对|风险|复核|扫描|review|check/i.test(
        text,
      );
    const reply: ContractTurn["reply"] =
      other && !review
        ? "otherTask"
        : chosen
        ? "confirm"
        : review
        ? "needFile"
        : "guide";
    let next = options;
    if (reply !== "otherTask") {
      const role = text.match(
        /(?:我(?:们|方)?(?:是|为|代表)?|作为|站在|代表|从)\s*(甲方|乙方|中立)/,
      )?.[1];
      const stance =
        role === "甲方" || role === "乙方" || role === "中立"
          ? role
          : options.stance;
      const mode = /联合|全面|综合.{0,5}涉税|涉税.{0,5}综合|both/i.test(text)
        ? "all"
        : /税|发票|开票|tax/i.test(text)
        ? "tax"
        : /综合|general/i.test(text)
        ? "general"
        : options.mode;
      next = { ...options, stance, mode };
    }
    const turn = { ...next, text, reply, file: chosen?.name };
    void run(async () => {
      const result = dialog
        ? await contractsApi.appendTurn(dialog.id, turn)
        : await contractsApi.createDialog(turn);
      remember(result);
      setOptions(next);
      setDraft("");
      requestAnimationFrame(() => composer.current?.focus());
    });
  }
  const choose = () => input.current?.click();
  const attach = (
    <Button
      size="small"
      icon={<Paperclip size={14} />}
      disabled={busy}
      onClick={choose}
    >
      {t("choose")}
    </Button>
  );
  return (
    <main
      className={s.entry}
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null))
          setDragging(false);
      }}
      onDrop={(e) => {
        e.preventDefault();
        pick(e.dataTransfer.files);
      }}
    >
      <div className={s.entryTop}>
        {options.customer_id && client && (
          <span title={client.label}>{client.label}</span>
        )}
        <Button
          size="small"
          type="text"
          icon={<FileText size={14} />}
          onClick={() => create(options)}
          disabled={busy}
        >
          {t("sample")}
        </Button>
      </div>
      <div className={s.conversation} data-empty={!last}>
        {!last ? (
          <div className={s.greeting}>
            <h1>{t(greeting())}</h1>
            <span>{t("entryHint")}</span>
            <div className={s.shortcuts}>
              {shortcuts.map(([label, prompt]) => (
                <button
                  type="button"
                  key={label}
                  disabled={busy}
                  onClick={() => {
                    setDraft(t(prompt));
                    requestAnimationFrame(
                      () => composer.current?.focus({ cursor: "end" }),
                    );
                  }}
                >
                  {t(label)}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className={s.thread} role="log" ref={thread}>
            {turns.map(({ text, file, reply }, i) => (
              <div key={i}>
                <div className={s.question}>
                  {text}
                  {file && (
                    <small>
                      <Paperclip size={13} />
                      {file}
                    </small>
                  )}
                </div>
                <div className={s.answer}>
                  <p>
                    {t(
                      i === turns.length - 1 && dialog?.record_id && !chosen
                        ? "reviewReady"
                        : i === turns.length - 1 && reply !== "otherTask"
                        ? chosen
                          ? "confirm"
                          : reply === "confirm"
                          ? "needFile"
                          : reply
                        : reply,
                    )}
                  </p>
                  {i === turns.length - 1 &&
                    (dialog?.record_id && !chosen ? (
                      <Button
                        size="small"
                        type="primary"
                        onClick={() => viewReview(dialog.record_id)}
                      >
                        {t("viewReview")}
                      </Button>
                    ) : reply === "otherTask" ? (
                      <Button
                        size="small"
                        onClick={() => {
                          setPendingPrefillText(text);
                          navigate("/chat", {
                            state: { newChat: true, prefillInput: text },
                          });
                        }}
                      >
                        {t("toChat")}
                      </Button>
                    ) : !chosen ? (
                      <div className={s.actions}>
                        {attach}
                        <small>{t("limits")}</small>
                      </div>
                    ) : (
                      <div className={s.form}>
                        <div className={s.fields}>
                          <label>
                            {t("customer")}
                            <Select
                              aria-label={t("customer")}
                              value={options.customer_id}
                              showSearch
                              optionFilterProp="label"
                              options={clients}
                              disabled={busy || !!dialog?.customer_id}
                              onChange={(customer_id) =>
                                setOptions({ ...options, customer_id })
                              }
                            />
                          </label>
                          <ScanOptions
                            value={options}
                            setValue={setOptions}
                            disabled={busy}
                          />
                        </div>
                        {clientError && (
                          <p role="alert">{t("customersFailed")}</p>
                        )}
                        <p>{t("privacy")}</p>
                        <div className={s.startRow}>
                          <span title={chosen.name}>{chosen.name}</span>
                          <Button
                            type="primary"
                            loading={busy}
                            onClick={() => create(options, chosen)}
                          >
                            {t("start")}
                          </Button>
                        </div>
                      </div>
                    ))}
                </div>
              </div>
            ))}
          </div>
        )}
        <div className={s.composer} data-drag={dragging}>
          {chosen && (
            <div className={s.attachment}>
              <FileText size={14} />
              <span>
                {t("contractFile")} {chosen.name}
              </span>
              <button
                type="button"
                aria-label={t("removeFile")}
                disabled={busy}
                onClick={() => setChosen(undefined)}
              >
                <X size={14} />
              </button>
            </div>
          )}
          <Input.TextArea
            ref={composer}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            variant="borderless"
            maxLength={5000}
            autoSize={{ minRows: 2, maxRows: 7 }}
            aria-label={t("entryHint")}
            placeholder={t("entryHint")}
            disabled={busy}
            onKeyDown={(event) => {
              if (event.nativeEvent.isComposing || event.keyCode === 229)
                return;
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                if (!event.repeat) send();
              }
              if (event.key === "Backspace" && !draft && chosen)
                setChosen(undefined);
            }}
          />
          <div className={s.composeBar}>
            <input
              ref={input}
              type="file"
              accept=".docx"
              hidden
              onChange={(e) => {
                pick(e.target.files);
                e.target.value = "";
              }}
            />
            <Tooltip
              title={
                dialog?.record_id
                  ? t("newFileDialog")
                  : t("pick") + " · " + t("limits")
              }
            >
              <button
                type="button"
                aria-label={t("pick")}
                disabled={busy}
                onClick={() =>
                  dialog?.record_id ? onError("newFileDialog") : choose()
                }
              >
                <Paperclip size={17} />
              </button>
            </Tooltip>
            <span className={s.spacer} />
            <Tooltip title={t("privacy")}>
              <span>{t("local")}</span>
            </Tooltip>
            <button
              type="button"
              className={s.send}
              aria-label={t("send")}
              disabled={busy || (!draft.trim() && !chosen)}
              onClick={send}
            >
              <ArrowUp size={17} />
            </button>
          </div>
        </div>
      </div>
    </main>
  );
}
