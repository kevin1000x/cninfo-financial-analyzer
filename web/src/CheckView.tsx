import { useCallback, useEffect, useRef, useState } from "react";
import { AskForm } from "@/components/AskForm";
import { CoveragePanel } from "@/components/CoveragePanel";
import { VerdictList } from "@/components/VerdictList";
import { Icon } from "@/components/Icon";
import { Button } from "@/components/ui";
import {
  getCoverage,
  verify,
  type Coverage,
  type VerifyResponse,
} from "@/lib/auditApi";

/** Mirrors `service.api.MAX_VERIFY_BYTES`. */
const MAX_VERIFY_BYTES = 8000;

/*
 * The conclusion-checking entry (`D-041`).
 *
 * ONE input box. The server decides whether what you pasted is a question or
 * a set of claims — there is no mode toggle here, and adding one would be a
 * second answer to a question the server already answers.
 *
 * Why one box works: checking is a SUPERSET of asking. To check
 * "净利率 50.6%" the system has to compute 净利率 first, so the old
 * question-and-answer path did not go away — it is inside the check, and the
 * only difference is whether you brought a number with you.
 */
export function CheckView() {
  const [coverage, setCoverage] = useState<Coverage | null>(null);
  const [coverageError, setCoverageError] = useState<string | null>(null);
  const [coverageRequest, setCoverageRequest] = useState(0);
  const [text, setText] = useState("");
  const input = useRef<HTMLTextAreaElement>(null);
  const [result, setResult] = useState<VerifyResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const inflight = useRef<AbortController | null>(null);

  useEffect(() => {
    const ctl = new AbortController();
    void (async () => {
      try {
        const data = await getCoverage(ctl.signal);
        if (!ctl.signal.aborted) setCoverage(data);
      } catch (err) {
        if (ctl.signal.aborted) return;
        setCoverageError(err instanceof Error ? err.message : String(err));
      }
    })();
    return () => ctl.abort();
  }, [coverageRequest]);

  useEffect(() => () => inflight.current?.abort(), []);

  const submit = useCallback(async (t: string) => {
    if (inflight.current) return;
    const ctl = new AbortController();
    inflight.current = ctl;
    setBusy(true);
    setResult(null);
    setError(null);
    try {
      const resp = await verify(t, ctl.signal);
      if (ctl.signal.aborted) return;
      setResult(resp);
    } catch (err) {
      if (ctl.signal.aborted) return;
      // "核不了" arrives as 200 + a report. Anything landing here is
      // transport, not the service declining — say which. Conflating them is
      // exactly the confusion this product exists to prevent.
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      inflight.current = null;
      if (!ctl.signal.aborted) setBusy(false);
    }
  }, []);

  function edit(next: string) {
    if (next === text) return;
    // A verdict must always refer to the text still visible in the editor.
    setText(next);
    setResult(null);
    setError(null);
  }

  function pick(code: string, year: number) {
    edit(`${code} ${year} 年的资产负债率是多少？`);
    input.current?.focus();
  }

  const report = result?.report ?? null;

  return (
    <>
      <section className="page-heading">
        <div>
          <h1>财报核查</h1>
          <p>选择公司和年份填入示例，或粘贴一段结论，逐条核对年报原文与计算依据。</p>
        </div>
      </section>

      {/* Coverage stays first at all widths. Lock the example buttons too so
          that a late response cannot be attributed to a different company. */}
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] lg:gap-5">
        <fieldset
          disabled={busy}
          className="min-w-0 wrap-anywhere lg:max-h-[32rem] lg:overflow-y-auto [&_button]:min-h-10 [&_h2]:text-sm [&_h2]:font-semibold [&_h2]:tracking-normal [&_h2]:text-fg"
        >
          <legend className="sr-only">可核查的公司和年份</legend>
          <CoveragePanel coverage={coverage} error={coverageError} onPick={pick} />
          {coverageError && (
            <Button
              type="button"
              size="sm"
              className="mt-3"
              onClick={() => {
                setCoverageError(null);
                setCoverageRequest(request => request + 1);
              }}
            >
              重新读取覆盖清单
            </Button>
          )}
        </fieldset>

        <AskForm
          inputRef={input}
          value={text}
          onChange={edit}
          onSubmit={submit}
          busy={busy}
          maxBytes={MAX_VERIFY_BYTES}
          label="财报结论或问题"
          placeholder="例如，贵州茅台 2023 年的资产负债率是多少？"
          submitLabel="开始核查"
          busyLabel="核查中…"
          emptyHint="先粘一段结论，或写一个问题。"
          hint="请写明公司、年份和指标。仅支持文本，请勿粘贴私人报表。"
          rows={6}
        />
      </div>

      <div aria-live="polite" aria-busy={busy} className="mt-5 wrap-anywhere">
        {error ? (
          <div
            role="alert"
            className="rounded-[10px] border border-red-500/30 bg-surface p-4 shadow-[var(--shadow-panel)]"
          >
            <div className="text-sm font-medium text-red-600 dark:text-red-400">
              未能完成核查
            </div>
            <p className="mt-1.5 text-xs leading-relaxed text-fg-2">
              {error}
              <br />
              未收到核查结果。已保留输入，请稍后重试。
            </p>
          </div>
        ) : null}

        {report && !error ? (
          <article className="overflow-hidden rounded-[10px] border border-border bg-surface shadow-[var(--shadow-panel)]">
            {/*
              🔴 First line, always: what the system read this as.
              Same idea as printing `matched_alias` on the evidence page — the
              reader has to be able to see a misreading at a glance instead of
              receiving a result that makes no sense to them.
            */}
            <header className="border-b border-border px-4 py-3.5">
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1.5">
                <span className="text-sm font-medium text-fg-2">
                  我把这段话读成
                </span>
                <span className="text-base font-semibold text-fg">
                  {report.read_as === "QUESTION" ? "一个提问" : "待核声明"}
                </span>
                {report.read_as === "STATEMENT" ? (
                  <span className="ml-auto font-mono text-xs text-fg-3 tabular-nums">
                    拆出 {report.claims.length} 条
                  </span>
                ) : null}
              </div>
              {report.read_as === "QUESTION" ? (
                <p className="mt-1.5 text-xs leading-relaxed text-fg-2">
                  这段话里没有待核的数值，系统将按提问处理。
                </p>
              ) : null}
            </header>

            {result?.model_note ? (
              <div className="border-b border-border px-4 py-3 text-[13px] leading-relaxed text-fg-2 text-pretty">
                {result.model_note}
              </div>
            ) : null}

            {report.read_as === "STATEMENT" ? (
              <div className="border-b border-border px-4 py-3.5">
                <VerdictList report={report} />
              </div>
            ) : null}

            <div className="px-4 py-3.5">
              <h2 className="flex items-center gap-2 text-sm font-semibold">
                <Icon name="file" size={16} />
                核查报告与证据链
              </h2>
              {/*
                Verbatim server output. `whitespace-pre-wrap` keeps the
                server's own line breaks and indentation — they carry the
                structure, and re-flowing here would destroy the alignment.
              */}
              <pre
                tabIndex={0}
                role="region"
                aria-label="核查报告原文"
                className="log-scroll mt-2.5 max-h-[32rem] overflow-auto rounded-md border border-border bg-surface-2 p-3 font-mono text-xs leading-[1.75] whitespace-pre-wrap text-fg-2 focus-visible:outline-accent"
              >
                {result?.page}
              </pre>
            </div>
          </article>
        ) : null}
      </div>
    </>
  );
}
