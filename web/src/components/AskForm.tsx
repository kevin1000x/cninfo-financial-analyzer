import { useId, useRef, useState } from "react";
import { Button } from "@/components/ui";
import { Icon } from "@/components/Icon";

interface Props {
  inputRef?: React.RefObject<HTMLTextAreaElement | null>;
  value: string;
  onChange(v: string): void;
  onSubmit(q: string): void;
  busy: boolean;
  /** Server-side cap, mirrored here so the counter matches what gets rejected. */
  maxBytes: number;
  /*
   * Copy is a prop, not a constant, because this form now serves an entry that
   * takes either a question or a pasted conclusion (`D-041`). Hard-coding
   * "问一个问题" there would tell the reader the box does less than it does.
   */
  label?: string;
  placeholder?: string;
  submitLabel?: string;
  busyLabel?: string;
  emptyHint?: string;
  hint?: string;
  rows?: number;
}

const encoder = new TextEncoder();

export function AskForm({
  inputRef,
  value,
  onChange,
  onSubmit,
  busy,
  maxBytes,
  label = "问一个问题",
  placeholder = "例如：600519 2023 年的资产负债率是多少…",
  submitLabel = "提问",
  busyLabel = "正在算…",
  emptyHint = "先写一个问题，再点提问。",
  hint = "请用文字提问，勿粘贴私人报表。",
  rows = 2,
}: Props) {
  const id = useId();
  const [attempted, setAttempted] = useState(false);
  const localRef = useRef<HTMLTextAreaElement>(null);
  const ref = inputRef ?? localRef;

  // Bytes, not characters: the server's limit is on UTF-8 bytes and a Chinese
  // question is 3 bytes per character. A character counter would tell the
  // reader they have room when they don't.
  const bytes = encoder.encode(value).length;
  const tooLong = bytes > maxBytes;
  const empty = value.trim() === "";
  const invalid = tooLong || (attempted && empty);

  function submit(e: React.FormEvent) {
    e.preventDefault();
    setAttempted(true);
    if (empty || tooLong || busy) {
      // The submit button stays enabled and this refuses instead (DESIGN.md
      // § 状态清单). A disabled button gives no reason: you click, nothing
      // happens, and there is nothing to read. Focusing the field puts the
      // cursor where the fix is; the hint says what is wrong.
      ref.current?.focus();
      return;
    }
    onSubmit(value);
  }

  return (
    <form
      onSubmit={submit}
      className="workbench-panel flex flex-col gap-3 p-4 sm:p-5 lg:self-stretch"
      aria-busy={busy}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <label htmlFor={id} className="text-base font-semibold">
          {label}
        </label>
        <span
          id={`${id}-bytes`}
          className={`font-mono text-xs tabular-nums ${tooLong ? "text-red-700" : "text-fg-3"}`}
        >
          {bytes} / {maxBytes} 字节
        </span>
      </div>

      <textarea
        id={id}
        ref={ref}
        rows={rows}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== "Enter" || !(e.ctrlKey || e.metaKey) || e.nativeEvent.isComposing) return;
          e.preventDefault();
          if (!e.repeat) e.currentTarget.form?.requestSubmit();
        }}
        aria-keyshortcuts="Control+Enter Meta+Enter"
        disabled={busy}
        aria-invalid={invalid}
        aria-describedby={`${id}-hint ${id}-bytes`}
        placeholder={placeholder}
        className={`w-full grow resize-y rounded-md border bg-surface px-3 py-2.5 text-base leading-relaxed text-fg placeholder:text-fg-3 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none disabled:opacity-60 sm:text-sm ${
          invalid ? "border-red-500" : "border-border-strong"
        }`}
      />

      <p
        id={`${id}-hint`}
        aria-live="polite"
        className={`text-xs leading-relaxed ${invalid ? "text-red-700" : "text-fg-2"}`}
      >
        {tooLong
          ? `超出 ${bytes - maxBytes} 字节，请缩短后提交。`
          : attempted && empty
            ? emptyHint
            : hint}
      </p>

      <div className="flex items-center justify-end gap-4">
        <span className="hidden text-xs text-fg-3 sm:inline">Ctrl / ⌘ + Enter 提交</span>
        <Button type="submit" variant="primary" className="w-full sm:w-auto" disabled={busy}>
          <Icon name="audit" size={17} />
          {busy ? busyLabel : submitLabel}
        </Button>
      </div>
    </form>
  );
}
