import { useEffect, useRef, useState, type RefObject } from "react";
import { Button } from "antd";
import { useTranslation } from "react-i18next";
import { message } from "@/utils/antdMessage";
import type { ContractParagraph } from "../../api/modules/contracts";
import { selectedPassage, type Passage } from "./ReviewTools";
import r from "./Review.module.less";

interface Props {
  paper: RefObject<HTMLDivElement>;
  paragraphs: ContractParagraph[];
  edit: (part: Passage) => void;
  lookup: (part: Passage) => void;
}

export default function ReviewSelection({
  paper,
  paragraphs,
  edit,
  lookup,
}: Props) {
  const { t } = useTranslation(undefined, { keyPrefix: "contracts" });
  const [bubble, setBubble] = useState<{
    top: number;
    left: number;
    part: Passage;
  }>();
  const tools = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const root = paper.current;
    const frame = root?.closest("[data-review]");
    if (!root || !frame) return;
    const hide = () => setBubble(undefined);
    function read() {
      const selection = document.getSelection();
      if (!root || !frame || !selection?.rangeCount || selection.isCollapsed)
        return hide();
      const range = selection.getRangeAt(0);
      if (!root.contains(range.startContainer)) return hide();
      const part = selectedPassage(root, paragraphs, range);
      if (!part || part.end - part.start > 4000) {
        message.warning(t(part ? "rvLimit" : "rvSelect"));
        return hide();
      }
      const rect = range.getBoundingClientRect();
      const box = frame.getBoundingClientRect();
      setBubble({
        part,
        left: Math.max(6, Math.min(box.width - 232, rect.left - box.left)),
        top: Math.max(
          4,
          Math.min(
            box.height - 46,
            rect.top - box.top < 48
              ? rect.bottom - box.top + 6
              : rect.top - box.top - 44,
          ),
        ),
      });
    }
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") hide();
      if (e.shiftKey && e.key.startsWith("Arrow")) read();
    };
    const outside = (e: Event) => {
      if (e.target instanceof Node && !tools.current?.contains(e.target))
        hide();
    };
    root.addEventListener("mouseup", read);
    root.addEventListener("touchend", read);
    root.addEventListener("scroll", hide, true);
    window.addEventListener("resize", hide);
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keyup", key);
    return () => {
      root.removeEventListener("mouseup", read);
      root.removeEventListener("touchend", read);
      root.removeEventListener("scroll", hide, true);
      window.removeEventListener("resize", hide);
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keyup", key);
    };
  }, [paper, paragraphs, t]);

  if (!bubble) return null;
  const { top, left, part } = bubble;
  const clear = () => {
    setBubble(undefined);
    document.getSelection()?.removeAllRanges();
  };
  return (
    <div
      ref={tools}
      style={{ left, top }}
      className={r.bubble}
      role="toolbar"
      aria-label={t("rvSelection")}
      onMouseDown={(e) => e.preventDefault()}
    >
      <Button
        type="text"
        size="small"
        onClick={() => {
          clear();
          lookup(part);
        }}
      >
        {t("rvLookup")}
      </Button>
      <Button
        type="primary"
        size="small"
        onClick={() => {
          clear();
          edit(part);
        }}
      >
        {t("edit")}
      </Button>
      <Button
        type="text"
        size="small"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(part.quote);
            message.success(t("rvCopied"));
            clear();
          } catch {
            message.warning(t("rvCopyError"));
          }
        }}
      >
        {t("rvCopy")}
      </Button>
    </div>
  );
}
