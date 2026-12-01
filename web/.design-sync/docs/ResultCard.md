---
category: Batch analysis
---

Terminal state of a finished job: the observation count, the xlsx path, and the two
ways forward (download, start over). Download errors surface inside the card rather
than as a toast — the failure belongs next to the button that caused it.

```jsx
<ResultCard
  jobId={job.id}
  rows={job.rows}
  resultPath={job.result_path}
  onReset={() => setJob(null)}
/>
```

Below two observations the card raises the z-score caveat by itself: TNI is
standardised across the result set, so a single row yields `nan`. Don't duplicate
that warning outside the card.
