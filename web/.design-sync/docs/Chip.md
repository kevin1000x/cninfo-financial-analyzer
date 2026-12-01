---
category: Primitives
---

A small status/label pill. Tone carries meaning, so pick it by what the state
*is*, not by what colour looks good.

| Tone | Means |
| --- | --- |
| `neutral` | no judgement — including outcomes that are correct but negative |
| `accent` | in progress / brand |
| `success` | finished, consistent |
| `warn` | needs a caveat (synthetic fixtures, undeclared basis) |
| `danger` | a real finding — reserved |

🔴 Do not paint "we can't check this" red. `NOT_COVERED` / `NOT_CHECKABLE` are
successful verdicts; styling them as failures sells a deliberate trade-off as a
defect (DESIGN.md § 结论核查).

```jsx
<Chip tone="accent" dot pulse>运行中</Chip>
<Chip tone="neutral">核不了 2</Chip>
<Chip tone="warn">不是真实公司</Chip>
```
