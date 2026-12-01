---
category: Batch analysis
---

The batch pipeline's entry point: 股票代码 × 年份范围 × 报告类型, plus where the
financial data for TNI comes from. It owns all of its own field state — the parent
supplies only `onSubmit` and `disabled`.

It derives and shows two things as you type: how many codes were recognised, and
the total task count (codes × years × report types). That count is the honest
estimate of how long the run will take.

```jsx
<JobForm onSubmit={(req) => createJob(req)} disabled={running} />
```

`disabled` greys the submit button only; fields stay editable so the reader can
keep preparing the next run while one is going.
