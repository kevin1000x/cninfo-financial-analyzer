import { Icon } from "./Icon";
import { memo, useEffect, useEffectEvent, useRef, useState } from "react";
import type { JobEvent, JobSnapshot, JobStatus, ReportTask } from "@/lib/types";
import type { Stock } from "@/lib/stocks";
import { cancelJob, downloadResult, getJob, streamJob } from "@/lib/api";
import { advanceEventId, type StreamEvent } from "@/lib/sse";
import { artifactPresentation, companyName, isActive, progressPercent, REPORT_LABELS, STATUS_LABELS, TASK_LABELS } from "@/lib/workbench";
import { Button, Chip } from "./ui";

interface Props {
  snapshot: JobSnapshot | null;
  preview: ReportTask[];
  stocks: Stock[];
  onTerminal(): void;
  onReset(): void;
}

// The selected report rows are the focal point. The three-stage rail and dark
// terminal are supporting layers. Rows use server task_progress only; a draft
// uses explicitly labelled unsubmitted rows, never invented completion data.
export function StreamView({ snapshot, preview, stocks, onTerminal, onReset }: Props) {
  const [job, setJob] = useState(snapshot);
  const [events, setEvents] = useState<Array<{ key: number; event: JobEvent }>>([]);
  const [error, setError] = useState<string | null>(null);
  const [connection, setConnection] = useState<string | null>(null);
  const [streamError, setStreamError] = useState<string | null>(null);
  const [recovery, setRecovery] = useState(0);
  const [snapshotError, setSnapshotError] = useState<string | null>(null);
  const [snapshotPending, setSnapshotPending] = useState(false);
  const [busy, setBusy] = useState<"cancel" | "download" | "sync" | "recover" | null>(null);
  const [clearedThrough, setClearedThrough] = useState(-1);
  const sequence = useRef(0);
  const watermark = useRef(0);
  const logRef = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);
  const jobId = snapshot?.id;
  const initialStatus = snapshot?.status;
  const releaseJob = useEffectEvent(onTerminal);
  useEffect(() => {
    if (!jobId || !initialStatus || !isActive(initialStatus)) return;
    const controller = new AbortController();
    let terminal = false;
    let closed = false;
    const refresh = () => {
      if (terminal) return;
      terminal = true;
      setSnapshotPending(true);
      void getJob(jobId, controller.signal).then(snapshot => {
        if (!controller.signal.aborted) { setJob(snapshot); setSnapshotError(null); }
      }).catch(() => {
        if (!controller.signal.aborted) setSnapshotError("任务已结束，但结果文件状态尚未确认。请重新读取状态。");
      }).finally(() => { if (!controller.signal.aborted) setSnapshotPending(false); });
      releaseJob();
    };
    const receive = (raw: StreamEvent) => {
      if (controller.signal.aborted || closed) return false;
      const next = advanceEventId(raw.id, watermark.current);
      if (next === null) return;
      watermark.current = next;
      let event: JobEvent;
      try { event = JSON.parse(raw.data) as JobEvent; }
      catch { return; }
      if (typeof event.history_saved === "boolean") setJob(previous => previous ? { ...previous, history_saved: event.history_saved, history_syncing: event.history_syncing ?? false } : previous);
      if (event.artifact_status) setJob(previous => previous ? { ...previous, artifact_status: event.artifact_status, artifact_error: event.artifact_error, artifact_durable: event.artifact_durable } : previous);
      if (event.type === "task_progress") {
        setJob(previous => previous ? { ...previous, progress: event.progress } : previous);
      } else if (event.type === "status") {
        const status = event.status as JobStatus;
        if (status in STATUS_LABELS) {
          setJob(previous => previous ? { ...previous, status } : previous);
          if (!isActive(status)) refresh();
        }
      } else if (event.type === "done") {
        setJob(previous => previous ? { ...previous, status: "done", rows: event.rows, result_path: event.result_path } : previous);
        refresh();
      } else if (event.type === "error") {
        setJob(previous => previous ? { ...previous, status: "error", error: event.error } : previous);
        refresh();
      }
      if (event.type === "log" || event.type === "done" || event.type === "error") {
        const entry = { key: sequence.current++, event };
        setEvents(previous => [...previous, entry].slice(-1000));
      }
      if (event.type === "eof") return false;
    };

    // streamJob already retries transient failures. A clean EOF without a
    // terminal event also needs confirmation, never a second job submission.
    const disconnected = (cause?: unknown) => {
      closed = true;
      if (controller.signal.aborted) return;
      setConnection(null);
      if (terminal) return;
      // Preserve actionable HTTP errors (e.g. a session that needs sign-in).
      setStreamError(cause instanceof Error && "status" in cause && cause.message
        ? cause.message
        : "进度连接已中断，任务可能仍在处理。请恢复原任务进度，无需重新提交。");
    };
    const connect = () => {
      void streamJob(jobId, controller.signal, receive, message => {
        if (!controller.signal.aborted && !closed && !terminal) setConnection(message);
      }).then(disconnected, disconnected);
    };
    if (!recovery) connect();
    else {
      // The previous effect was aborted before this request. Keep the log's
      // event watermark so reconnecting cannot duplicate its replayed prefix.
      void getJob(jobId, controller.signal).then(latest => {
        if (controller.signal.aborted) return;
        if (latest.id !== jobId || !Object.hasOwn(STATUS_LABELS, latest.status)) {
          throw new Error("无法确认原任务的状态，请重试。");
        }
        setJob(latest);
        setStreamError(null);
        setSnapshotError(null);
        if (isActive(latest.status)) connect();
        else releaseJob();
      }).catch(err => {
        if (!controller.signal.aborted) setStreamError(err instanceof Error && err.message ? err.message : "读取任务状态失败，请重试。");
      }).finally(() => { if (!controller.signal.aborted) setBusy(null); });
    }
    return () => controller.abort();
  }, [jobId, initialStatus, recovery]);
  useEffect(() => {
    if (logRef.current && pinned.current) logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [events.length]);

  const active = !!job && isActive(job.status);
  const items = job ? job.progress?.items ?? [] : preview;
  const total = job?.progress?.total ?? (job ? 0 : preview.length);
  const settled = job?.progress?.done ?? 0;
  const percentage = progressPercent(job?.progress);
  const reach = !job ? 0 : job.status === "done" ? 3 : job.status === "pending" ? 0 : total > 0 && settled === total ? 2 : 1;
  const visibleEvents = events.filter(item => item.key > clearedThrough);
  const names = job ? job.spec.company_names : Object.fromEntries(stocks.map(stock => [stock.code, stock.name]));
  const artifact = job ? artifactPresentation(job) : null;
  async function action(kind: "cancel" | "download" | "sync") {
    if (!job) return;
    setBusy(kind); setError(null);
    try {
      if (kind === "download") await downloadResult(job.id);
      else if (kind === "sync") { setJob(await getJob(job.id)); setSnapshotError(null); }
      else await cancelJob(job.id);
    } catch (err) {
      const message = err instanceof Error ? err.message : "操作失败，请重试。";
      if (kind === "download") setSnapshotError(message);
      else setError(message);
    }
    finally { setBusy(null); }
  }
  return <section className="workbench-panel task-workspace" aria-label="任务工作区">
    <div className="panel-heading"><h2><Icon name="progress" size={19} />任务进度</h2><div className="flex items-center gap-2">{job ? <Chip tone={job.status === "error" ? "danger" : active ? "accent" : "neutral"} dot pulse={active}>{STATUS_LABELS[job.status]}</Chip> : <span className="eyebrow">{preview.length ? "配置预览 · 尚未提交" : "等待开始"}</span>}{job && <Button size="sm" variant="ghost" onClick={onReset} disabled={active}><Icon name="plus" />新分析</Button>}</div></div>
    <ol className="task-stepper" aria-label="分析阶段">{["接收任务", "逐份处理", "汇总导出"].map((label, index) => <li key={label} className={index < reach ? "is-done" : job && index === reach && active ? "is-current" : ""} aria-current={job && index === reach && active ? "step" : undefined}><span className="step-marker">{index < reach ? "✓" : index + 1}</span><span>{label}</span></li>)}</ol>
    <div className="progress-summary" aria-live="polite"><div className="progress-track" role="progressbar" aria-label="已处理报告" aria-valuemin={0} aria-valuemax={total || 1} aria-valuenow={settled}><span style={{ width: `${percentage}%` }} /></div><span>{job ? `${settled} / ${total}` : `${total} 份报告`}</span></div>
    {job?.progress && settled > 0 && <p className="px-5 pb-3 text-[11px] text-fg-3">已处理 {settled} 份 · 成功 {job.progress.succeeded} · 失败 {job.progress.failed} · 跳过 {job.progress.items.filter(item => item.status === "skipped").length}</p>}
    {active && streamError && <div className="mx-5 mb-4 flex flex-wrap items-center gap-3 rounded border border-amber-300 bg-amber-50 px-3 py-2 text-xs leading-relaxed text-amber-900">
      <p className="min-w-0 flex-1 basis-48 wrap-anywhere" role="alert">{streamError}</p>
      <Button size="sm" disabled={busy !== null} onClick={() => {
        setBusy("recover");
        setError(null);
        setRecovery(recovery + 1);
      }}><Icon name="refresh" />{busy === "recover" ? "读取进度中…" : "恢复任务进度"}</Button>
    </div>}
    {job?.history_saved === false && job.history_syncing && <div className="mx-5 mb-4 flex items-center justify-between gap-2 rounded border border-border bg-surface-2 px-3 py-2 text-xs text-fg-2"><p role="status">正在同步历史…</p><Button size="sm" variant="ghost" disabled={busy !== null || (active && !!streamError)} onClick={() => void action("sync")}>{busy === "sync" ? "读取中…" : "刷新同步状态"}</Button></div>}
    {job?.history_saved === false && !job.history_syncing && <div className="mx-5 mb-4 rounded border border-amber-300 bg-amber-50 px-3 py-2 text-xs leading-relaxed text-amber-800"><p role="alert">历史同步失败。请保留当前页面，并及时下载可用结果；任务尚未确认保存到云端。</p><Button size="sm" variant="ghost" className="mt-1" disabled={busy !== null || (active && !!streamError)} onClick={() => void action("sync")}>{busy === "sync" ? "同步中…" : "重试同步"}</Button></div>}
    {!items.length ? <div className="workspace-empty draft-empty">
      <img src="/art/reports.jpg" width="600" height="400" alt="" />
      <h3>{job ? "尚无逐份处理记录" : "待分析的报告将在这里显示"}</h3>
      <p>{job ? "任务已保存，暂时没有逐份报告的状态。" : "搜索公司或粘贴股票代码，提交前可预览报告清单。"}</p>
    </div> :
    <div className="report-table-wrap"><table className="research-table"><caption className="sr-only">{job ? "当前批次逐份报告状态" : "当前配置预览，未开始执行"}</caption><thead><tr><th>公司名称</th><th>报告期</th><th>类型</th><th>状态</th><th>处理阶段</th></tr></thead><tbody>
      {items.map(item => {
        const name = companyName(item.code, names);
        return <tr key={`${item.code}-${item.year}-${item.report_type}`}><td><span className="company-name">{name ?? item.code}</span>{name && <span className="table-meta font-mono">{item.code}</span>}</td><td className="font-mono">{item.year}</td><td>{REPORT_LABELS[item.report_type] ?? item.report_type}</td><td><span className={`row-status ${job ? `status-${item.status}` : ""}`}><span aria-hidden="true">{!job ? "·" : item.status === "done" ? "✓" : item.status === "error" ? "!" : item.status === "running" ? "◌" : "·"}</span>{job ? TASK_LABELS[item.status] : "未提交"}</span></td><td className="stage-cell" title={item.error}>{job ? stageLabel(item.stage) : "配置预览"}{item.error && <span className="table-meta text-red-700">{item.error}</span>}</td></tr>;
      })}
    </tbody></table></div>}
    {job && <div className="task-actions"><div><span className="font-mono text-xs text-fg-3">批次 {job.id.slice(0, 8)}</span>{job.rows !== undefined && !active && <span className="ml-3 text-xs text-fg-2">{job.rows} 条观测值</span>}</div><div className="flex gap-2">{active && <Button variant="danger-ghost" size="sm" disabled={busy !== null} onClick={() => void action("cancel")}>{busy === "cancel" ? "取消中…" : "取消任务"}</Button>}{job.status === "done" && <Button variant="primary" size="sm" disabled={!job.download_available || busy !== null || snapshotPending || !!snapshotError} onClick={() => void action("download")}><Icon name="download" />{busy === "download" ? "下载中…" : snapshotPending ? "确认结果…" : snapshotError || job.download_available === undefined ? "结果状态待确认" : job.download_available ? "下载 xlsx" : artifact?.label}</Button>}</div></div>}
    {snapshotError && <div className="mx-5 mb-3 text-xs leading-relaxed text-fg-2"><p role="alert">{snapshotError}</p><Button size="sm" className="mt-2" disabled={busy !== null} onClick={() => void action("sync")}>{busy === "sync" ? "读取中…" : "刷新附件状态"}</Button></div>}
    {job?.status === "done" && job.download_available !== undefined && artifact && !snapshotError && !snapshotPending && <div className={`mx-5 mb-3 text-xs leading-relaxed ${artifact.warning ? "text-amber-800" : "text-fg-3"}`}><p role={artifact.warning ? "alert" : "status"}>{artifact.message}</p>{artifact.refresh && <Button size="sm" className="mt-2" disabled={busy !== null} onClick={() => void action("sync")}>{busy === "sync" ? "读取中…" : "刷新附件状态"}</Button>}</div>}
    {job?.error && <p role="alert" className="mx-5 mb-3 text-xs leading-relaxed text-red-700">{job.error}</p>}
    {error && <p role="alert" className="mx-5 mb-3 text-xs leading-relaxed text-red-700">{error}</p>}
    {connection && <p role="status" className="mx-5 mb-3 text-xs text-fg-3">{connection}</p>}
    <section className={job ? "terminal" : "terminal terminal-preview"} aria-label="处理记录"><header><h3><Icon name="terminal" /><span className={active ? "terminal-indicator active" : "terminal-indicator"} />处理记录</h3><button type="button" disabled={!visibleEvents.length} onClick={() => setClearedThrough(sequence.current - 1)}>清空显示</button></header>
      <div ref={logRef} className="terminal-body log-scroll" onScroll={event => { const element = event.currentTarget; pinned.current = element.scrollHeight - element.scrollTop - element.clientHeight < 24; }}>
        {!visibleEvents.length && <div className="terminal-empty"><div>{!job ? "等待创建分析任务" : active ? streamError ? "等待恢复任务进度" : "连接中，正在读取任务事件…" : clearedThrough >= 0 ? "当前显示已清空" : "这是已保存的任务记录"}<p>{!job ? "处理开始后，公告获取、文本解析与导出记录将显示在这里。" : active ? "进度以服务端实际处理为准。" : "历史状态已保留；此处仅显示本次连接收到的事件。"}</p></div></div>}
        {visibleEvents.map(({ key, event }) => <EventRow key={key} event={event} />)}
      </div>
    </section>
  </section>;
}

function stageLabel(stage: string): string {
  const labels: Record<string, string> = { pending: "等待处理", querying: "查询公告", download: "获取公告", downloading: "获取公告", parse: "解析 PDF", parsing: "解析 PDF", analyze: "文本分析", analyzing: "文本分析", analyzing_cached: "分析缓存文本", export: "汇总导出", completed: "处理完成", no_announcements: "无匹配公告", query_error: "公告查询失败", cached_result: "已有分析结果", download_error: "下载失败", parse_error: "解析失败", no_mda: "未找到分析章节", process_error: "处理失败", done: "处理完成", error: "处理失败", skipped: "已跳过" };
  return labels[stage] ?? (stage || "—");
}
const EventRow = memo(function EventRow({ event }: { event: JobEvent }) {
  if (event.type === "log") return <div className={`terminal-line ${event.level === "ERROR" ? "log-error" : event.level === "WARNING" || event.level === "WARN" ? "log-warn" : ""}`}><time>{new Date(event.ts).toLocaleTimeString("zh-CN", { hour12: false })}</time><span>{event.message}</span></div>;
  if (event.type === "done") return <div className="terminal-line log-success">✓ 分析完成 · {event.rows} 条观测值</div>;
  if (event.type === "error") return <div className="terminal-line log-error">! {event.error}</div>;
  return null;
});
