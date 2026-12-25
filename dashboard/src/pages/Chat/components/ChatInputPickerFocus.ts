import type { KeyboardEvent } from "react";

export function moveComposerFocus(event: KeyboardEvent<HTMLDivElement>) {
  if (!["ArrowDown", "ArrowUp"].includes(event.key)) return;
  const items = Array.from(
    event.currentTarget.querySelectorAll<HTMLElement>(
      "input:not(:disabled), button:not(:disabled)",
    ),
  );
  const index = items.indexOf(event.target as HTMLElement);
  if (index < 0) return;
  event.preventDefault();
  items[
    (index + (event.key === "ArrowDown" ? 1 : -1) + items.length) % items.length
  ].focus();
}
