---
category: Primitives
---

The product mark: a rounded square of ruled lines (the annual report) with an
accent dot (the reading). Inherits `--fg` and `--accent`, so it flips with the
theme automatically.

It has **no intrinsic size** — always pass a size class, or it fills its container.

```jsx
<header className="flex items-center gap-2.5 border-b border-border bg-surface px-4 py-3">
  <Logomark className="h-7 w-7" />
  <span className="text-sm font-semibold tracking-tight">巨潮年报分析</span>
</header>
```
