import { useEffect, useState } from "react";
import { downloadResult, listJobs } from "@/lib/api";
import type { JobSummary } from "@/lib/types";
import { artifactPresentation, companyName, formatDate, isActive, REPORT_LABELS, STATUS_LABELS } from "@/lib/workbench";
import { Button, Chip } from "./ui";

// Saved batches are a research ledger, not decorative metrics. Dates, outcome,
// and attachment availability lead; empty/error states keep the same table.
export function HistoryView({ onOpen }: { onOpen(job: JobSummary): Promise<void> }) {
  const [data, setData] = useState<{ items: JobSummary[]; total: number } | null>(null);
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    void listJobs(offset, controller.signal).then(result => { if (!controller.signal.aborted) { setData(result); setError(null); } })
      .catch(err => { if (!controller.signal.aborted) setError(err instanceof Error ? err.message : "无法读取历史记录。"); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [offset, revision]);
  async function run(job: JobSummary, download: boolean) {
    setBusy(job.id); setError(null);
    try { if (download) await downloadResult(job.id); else await onOpen(job); }
    catch (err) { setError(err instanceof Error ? err.message : "暂时无法读取这条记录。"); }
    finally { setBusy(null); }
  }
  function page(next: number) { setLoading(true); setData(null); setOffset(next); }
  return <section className="workbench-panel history-panel" aria-label="任务历史">
    <div className="panel-heading"><div><h2>分析记录</h2><p className="mt-1 text-xs text-fg-3">按账户保存的研究批次，随时回看处理状态。</p></div><Button size="sm" disabled={loading} onClick={() => { setLoading(true); setRevision(value => value + 1); }}>刷新</Button></div>
    {error && <p role="alert" className="inline-error mx-5 mb-4">{error}</p>}
    <div className="report-table-wrap"><table className="research-table history-table"><caption className="sr-only">已保存的分析任务</caption><thead><tr><th>研究批次</th><th>报告范围</th><th>状态</th><th>更新时间</th><th>操作</th></tr></thead><tbody>
      {loading && !data ? <tr><td colSpan={5}><p role="status" className="py-12 text-center text-fg-3">正在读取研究记录…</p></td></tr> : data?.items.map(job => {
        const codes = job.spec.company_codes.slice(0, 2);
        const namedCodes = codes.filter(code => companyName(code, job.spec.company_names));
        const artifact = artifactPresentation(job);
        return <tr key={job.id}>
          <td><span className="company-name">{codes.map(code => companyName(code, job.spec.company_names) ?? code).join(" · ")}{job.spec.company_codes.length > 2 ? ` 等 ${job.spec.company_codes.length} 家` : ""}</span>{namedCodes.length > 0 && <span className="table-meta font-mono">{namedCodes.join(" · ")}</span>}<span className="table-meta">批次 {job.id.slice(0, 8)}</span></td>
          <td><span>{job.spec.years.join("、")}</span><span className="table-meta">{job.spec.report_types.map(type => REPORT_LABELS[type] ?? type).join(" / ")} · {job.progress.total} 份</span></td>
          <td><Chip tone={job.status === "error" ? "danger" : isActive(job.status) ? "accent" : "neutral"}>{STATUS_LABELS[job.status]}</Chip><span className="table-meta">{job.progress.done} / {job.progress.total} 已处理</span></td>
          <td className="font-mono text-xs">{formatDate(job.updated_at)}</td>
          <td><div className="flex items-center gap-2"><Button size="sm" variant="ghost" disabled={busy !== null} onClick={() => void run(job, false)}>{busy === job.id ? "读取中…" : "查看"}</Button>{job.download_available && <Button size="sm" disabled={busy !== null} onClick={() => void run(job, true)}>下载</Button>}</div>{job.status === "done" && <span className={`table-meta ${artifact.warning ? "text-amber-800" : ""}`} title={artifact.message}>{artifact.label}</span>}</td>
        </tr>;
      })}
      {!loading && data && !data.items.length && <tr><td colSpan={5}><div className="workspace-empty"><span className="empty-record-icon" aria-hidden="true">↗</span><h3>还没有分析记录</h3><p>开始第一批年报分析，处理状态会自动保存到这里。</p><a className="text-action mt-3" href="#/">开始研究 →</a></div></td></tr>}
    </tbody></table></div>
    <div className="history-footer"><span>{data ? `${data.total} 个研究批次` : "任务历史"}</span><div className="flex items-center gap-3"><Button size="sm" disabled={loading || offset === 0} onClick={() => page(Math.max(0, offset - 20))}>上一页</Button><span>第 {Math.floor(offset / 20) + 1} 页</span><Button size="sm" disabled={loading || !data || offset + data.items.length >= data.total} onClick={() => page(offset + 20)}>下一页</Button></div></div>
    <p className="border-t border-border px-5 py-3 text-xs leading-relaxed text-fg-3">标记“云端已保存”的附件可在服务重启后下载；旧记录未保存的附件可能已缺失。未完成的任务在服务重启时会标记为中断。</p>
  </section>;
}
