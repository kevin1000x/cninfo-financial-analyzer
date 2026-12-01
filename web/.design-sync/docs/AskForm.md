---
category: Claim check
---

One controlled textarea plus a submit. Every string is a prop because the same
component serves both entries: 问一个问题 in the batch view and 粘一段结论 in the
check view (核查是问答的超集 — without a number in it, a paste is just a question).

Two details worth keeping when you reuse it:

- The counter is in **UTF-8 bytes**, not characters, because the server's cap is.
  A Chinese character is 3 bytes; a character counter would promise room that
  isn't there.
- The submit button stays enabled when the field is empty. Submitting focuses the
  field and explains, instead of going dead with no reason.

```jsx
const [q, setQ] = useState("");
<AskForm
  value={q}
  onChange={setQ}
  onSubmit={verify}
  busy={busy}
  maxBytes={2000}
  label="粘一段结论"
  submitLabel="逐条核"
  rows={3}
/>
```
