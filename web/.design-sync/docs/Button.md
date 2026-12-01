---
category: Primitives
---

The only button in the system. Four variants, two sizes, and nothing else — if a
new button role appears, the answer is usually one of these four, not a fifth.

- `primary` — the emerald call-to-action. At most one per view (提交任务, 提问, 下载 xlsx).
- `secondary` — hairline border on surface. The default; use it for everything ordinary.
- `ghost` — text only. Low-stakes, high-frequency actions (取消, 重置).
- `danger-ghost` — text only until hover, then red. Destructive but reversible.

Sizes: `md` (36px) everywhere; `sm` (28px) only in dense toolbars.

```jsx
<Button variant="primary" type="submit" disabled={busy}>
  {busy ? "正在算…" : "提问"}
</Button>
<Button onClick={reset}>新任务</Button>
```

Keep submit buttons **enabled** while a form is invalid (DESIGN.md § 状态清单): a
disabled button gives the reader no reason. Let the submit handler refuse and say why.
