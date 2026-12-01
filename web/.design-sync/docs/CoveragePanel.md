---
category: Claim check
---

Scope before input. This panel goes **above** the question box, for the same reason
an audit report declares its scope limitation at the front rather than in a note at
the back: the fastest way to lose the auditability claim is to look like you can
answer about any company and then answer about one you hold no data for.

Its load-bearing job is that real annual reports and synthetic fixtures never look
alike, **and not by colour alone**:

- real — solid `border-strong`, shows the 简称
- synthetic — **dashed** border, amber wash, a `warn` chip reading 不是真实公司, and
  deliberately **no company name** (fixture names are invented; showing one invites
  the reader to go look up a company that doesn't exist)

`coverage.notice` is server-authored and rendered verbatim. Clicking a chip calls
`onPick(stockCode, year)` to prefill the question box.

```jsx
<CoveragePanel coverage={coverage} error={err} onPick={prefill} />
```
