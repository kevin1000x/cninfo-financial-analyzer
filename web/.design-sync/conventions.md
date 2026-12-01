## How to build with this design system

A research workbench for Chinese annual-report analysis: calm, dense, precise —
closer to a financial terminal than a marketing page. Paper-neutral greys, a
single ink-green accent, hairline borders. No gradients, no hero blocks, no
decorative colour.

### Setup: none

There is **no provider, no theme object and no context anywhere in this library** —
every component is a plain function of its props. Load the bundle's `styles.css`
and render components directly:

```jsx
<Button variant="primary">提交任务</Button>
```

Light/dark is driven **only** by `prefers-color-scheme`. The semantic tokens flip
themselves in a single media query; there is no `.dark` class and no `data-theme`
attribute to toggle, so don't write one — and don't hard-code a light-mode colour
where a token exists, or the dark theme silently breaks.

### Styling: Tailwind v4 utilities over semantic tokens

Style with utility classes, and reach for the **semantic** colour names rather
than the raw palette. These are the real families (all compiled and shipped):

| Family | Classes |
| --- | --- |
| Surfaces | `bg-canvas` (page), `bg-surface` (cards/panels), `bg-surface-2` (inputs, embedded panes) |
| Text, four levels | `text-fg` → `text-fg-2` → `text-fg-3` → `text-fg-4` |
| Borders | `border-border` (hairline dividers), `border-border-strong` (control outlines) |
| Accent | `bg-accent`, `text-accent`, `text-accent-fg` (on accent), `bg-accent-soft` |
| Type | `font-sans`, `font-mono`, `text-xs…text-4xl`, `tabular-nums`, `text-balance`, `text-pretty` |
| Motion | `ease-out-expo`, `duration-150`, `animate-log-in` |
| Depth | `border` + `shadow-[var(--shadow-panel)]` |

⚠️ The stylesheet is a **finite compiled set** (~470 classes), not a live Tailwind
engine: a class that wasn't compiled renders as nothing at all, silently. Stay
inside the vocabulary above plus standard layout/spacing/sizing utilities on the
4px scale (`gap-*`, `p-*`, `m-*`, `grid-cols-1…6`, `max-w-*`, `w-full`, `flex`,
`items-*`, `justify-*`, `sm:`/`md:`/`lg:` variants). **Raw palette colours
(`bg-blue-500`, `text-slate-700`) are not compiled** — use the tokens.

House rules worth keeping:

- **Depth comes from borders, not shadows.** Light mode adds one very light
  `shadow-[var(--shadow-panel)]`; dark mode layers with borders alone.
- **Radius scale:** controls `rounded-md` (6px) · cards `rounded-[10px]` · large
  containers `rounded-xl`.
- **Every dynamic number gets `tabular-nums`** — counts, timers, row totals, stock
  codes. Digits must not jitter as they update.
- **Animate `transform`/`opacity` only**, 120–200ms, `ease-out-expo`. Never
  `transition: all`.
- Scrollable log/terminal panes take the `log-scroll` class for the quiet scrollbar.

### Where the truth lives

- `guidelines/DESIGN.md` — the project's own design law: intent, rejected defaults,
  the full token table, the required state checklist. Read it before designing a
  new screen; it is authoritative over this summary.
- `styles.css` and the `_ds_bundle.css` it imports — every token and class that
  actually exists.
- `components/<group>/<Name>/<Name>.prompt.md` — per-component usage, including the
  rules that are not stylistic (what `VerdictList` must never colour red, why
  `CoveragePanel` marks fixtures with a dashed border rather than a colour).

### A typical composition

```jsx
<section className="rounded-[10px] border border-border bg-surface shadow-[var(--shadow-panel)]">
  <header className="border-b border-border px-4 py-2.5">
    <h2 className="text-xs font-medium tracking-widest text-fg-4 uppercase">
      本次任务
    </h2>
  </header>
  <div className="flex flex-col gap-3 px-4 py-3.5">
    <div className="flex items-center gap-2">
      <Chip tone="accent" dot pulse>运行中</Chip>
      <span className="font-mono text-xs text-fg-3 tabular-nums">12/42</span>
    </div>
    <p className="text-[13px] leading-relaxed text-fg-2 text-pretty">
      正在处理示例公司甲的 2023 年年报。
    </p>
    <Button variant="ghost" size="sm" className="self-start">取消</Button>
  </div>
</section>
```
