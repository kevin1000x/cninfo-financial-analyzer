---
category: Claim check
---

The signature element of the check view: an **index** into the report, never a
retelling of it. Every string rendered here is copied verbatim out of the JSON —
the claim text, the verdict's own meaning, the reason, what was inherited. The one
human-readable contract lives server-side and is printed in full below this list.

Two rules it exists to enforce:

1. **All five counts, always** — including the zeros. A missing chip and a zero are
   not the same statement.
2. **核不了 (`NOT_COVERED`) and 不是可核声明 (`NOT_CHECKABLE`) are neutral.** They are
   correct outcomes of a deliberately narrow coverage. Red belongs to
   `INCONSISTENT` alone — that is the finding this page exists to surface.

`claim.inherited` is printed whenever the subject or period was carried over from an
earlier sentence. Never drop it to save a row: if the system inherited the wrong
company or year, that line is the only place a reader can see it.

```jsx
<VerdictList report={report} />
```
