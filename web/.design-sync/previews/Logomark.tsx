import { Chip, Logomark } from "@/components/ui";

/*
 * Logomark takes only `className` — it has no intrinsic size, so a preview
 * without a size class stretches to fill the card. Always give it one.
 */

export function Sizes() {
  return (
    <div className="flex items-end gap-4">
      <Logomark className="h-5 w-5" />
      <Logomark className="h-8 w-8" />
      <Logomark className="h-12 w-12" />
    </div>
  );
}

export function InAppHeader() {
  return (
    <header className="flex items-center gap-2.5 border-b border-border bg-surface px-4 py-3">
      <Logomark className="h-7 w-7" />
      <span className="text-sm font-semibold tracking-tight text-fg">
        巨潮年报分析
      </span>
      <Chip tone="neutral" className="ml-auto">
        研究工作台
      </Chip>
    </header>
  );
}
