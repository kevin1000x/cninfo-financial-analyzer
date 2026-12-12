import { useCallback, useEffect, useId, useRef, useState } from "react";
import { ApiError, deleteJob, downloadResult, listJobs } from "@/lib/api";
import type { JobSummary } from "@/lib/types";
import { artifactPresentation, companyName, formatDate, isActive, REPORT_LABELS, STATUS_LABELS } from "@/lib/workbench";
import { filterHistory } from "@/lib/historyFilter";
import { Icon } from "./Icon";
import { Button, Chip } from "./ui";

type HistoryPage = { items: JobSummary[]; total: number };
type HistoryAction = "open" | "download" | "rerun" | "delete";
interface Props {
  onOpen(job: JobSummary): Promise<void>;
  onRerun(job: JobSummary): Promise<void>;
  onDeleted(id: string): void;
  onDeletePending?(id: string): void;
  running?: boolean;
}

// Destructive actions wait for server confirmation. A failed storage cleanup
// remains visible and retryable instead of optimistically disappearing.
export function HistoryView({ onOpen, onRerun, onDeleted, onDeletePending, running = false }: Props) {
  const [data, setData] = useState<HistoryPage | null>(null);
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<{ id: string; action: HistoryAction } | null>(null);
  const locked = useRef(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<JobSummary | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [failedDeleteId, setFailedDeleteId] = useState<string | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const cancelButton = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const deleteTrigger = useRef<HTMLElement | null>(null);
  const titleId = useId();
  const descriptionId = useId();

  const applyPage = useCallback((result: HistoryPage) => {
    if (!result.items.length && offset > 0) {
      setQuery(""); setData(null); setLoading(true);
      setOffset(Math.max(0, Math.min(offset - 20, Math.floor(Math.max(0, result.total - 1) / 20) * 20)));
    } else { setData(result); setLoading(false); }
  }, [offset]);
  useEffect(() => {
    const controller = new AbortController();
    void listJobs(offset, controller.signal).then(result => {
      if (!controller.signal.aborted) { applyPage(result); setError(null); setFailedDeleteId(null); }
    }).catch(err => {
      if (!controller.signal.aborted) { setError(err instanceof Error ? err.message : "无法读取历史记录。"); setLoading(false); }
    });
    return () => controller.abort();
  }, [offset, revision, applyPage]);
  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (deleteTarget && !element.open) { element.showModal(); cancelButton.current?.focus(); }
    else if (!deleteTarget && element.open) element.close();
  }, [deleteTarget]);

  async function run(job: JobSummary, action: Exclude<HistoryAction, "delete">) {
    if (locked.current) return;
    locked.current = true; setBusy({ id: job.id, action }); setError(null); setNotice(null);
    try {
      if (action === "download") await downloadResult(job.id);
      else if (action === "rerun") await onRerun(job);
      else await onOpen(job);
    } catch (err) { setError(err instanceof Error ? err.message : "暂时无法读取这条记录。"); }
    finally { locked.current = false; setBusy(null); }
  }
  function page(next: number) { setQuery(""); setLoading(true); setData(null); setOffset(next); }
  function refresh() { setLoading(true); setRevision(value => value + 1); }
  function closeDelete(deleted = false) {
    if (locked.current && !deleted) return;
    dialog.current?.close(); setDeleteTarget(null); setDeleteError(null);
    if (deleted || !deleteTrigger.current?.isConnected) heading.current?.focus();
    else deleteTrigger.current.focus();
  }
  async function confirmDelete() {
    if (!deleteTarget || locked.current) return;
    const target = deleteTarget;
    locked.current = true; setBusy({ id: target.id, action: "delete" }); setDeleteError(null); setNotice(null);
    const complete = (result?: HistoryPage) => {
      onDeleted(target.id); setFailedDeleteId(null); setError(null);
      setNotice("记录及附件已删除。"); closeDelete(true);
      if (result) applyPage(result); else refresh();
    };
    try { await deleteJob(target.id); complete(); }
    catch (err) {
      // A successful delete response can be lost. Only a fresh list confirming
      // absence turns a subsequent 404 into completion.
      try {
        const result = await listJobs(offset);
        if (err instanceof ApiError && err.status === 404 && !result.items.some(job => job.id === target.id)) { complete(result); return; }
        if (result.items.some(job => job.id === target.id)) setData(result);
        if (result.items.find(job => job.id === target.id)?.deletion_pending) onDeletePending?.(target.id);
      } catch { /* Keep the row and confirmation available when reconciliation fails. */ }
      setFailedDeleteId(target.id);
      setDeleteError(`删除未完成。${err instanceof Error ? err.message : "请稍后重试。"}`);
    } finally { locked.current = false; setBusy(null); }
  }
  const rows = filterHistory(data?.items ?? [], query);
  const filtered = !!query.trim();
  const disabled = loading || busy !== null;
  return <section className="workbench-panel history-panel" aria-label="任务历史">
    <div className="panel-heading history-heading">
      <div>
        <h2 ref={heading} tabIndex={-1}><Icon name="history" size={19} />分析记录</h2>
        {data && <p aria-live="polite" className="mt-1 text-xs text-fg-3">
          {filtered ? `本页匹配 ${rows.length} / ${data.items.length} 个批次` : "可按公司、代码、年份或批次搜索本页"}
        </p>}
      </div>
      <div className="history-tools">
        <label className="history-search">
          <Icon name="search" />
          <input type="search" aria-label="在本页搜索公司、代码、年份或批次" placeholder="筛选本页记录"
            value={query} disabled={disabled || !data?.items.length}
            onChange={event => setQuery(event.target.value)} />
        </label>
        <Button size="sm" disabled={disabled} onClick={refresh}><Icon name="refresh" />刷新</Button>
      </div>
    </div>
    {error && <p role="alert" className="inline-error mx-5 mb-4">{error}</p>}
    {notice && <p role="status" className="mx-5 mb-4 text-xs text-accent">{notice}</p>}
    <div className="report-table-wrap"><table className="research-table history-table"><caption className="sr-only">已保存的分析任务</caption><thead><tr><th>研究批次</th><th>报告范围</th><th>状态</th><th>更新时间</th><th>操作</th></tr></thead><tbody>
      {loading && !data ? <tr><td colSpan={5}><p role="status" className="py-12 text-center text-fg-3">正在读取研究记录…</p></td></tr> : rows.map(job => {
        const codes = job.spec.company_codes.slice(0, 2);
        const namedCodes = codes.filter(code => companyName(code, job.spec.company_names));
        const artifact = artifactPresentation(job);
        const deleting = job.deletion_pending || failedDeleteId === job.id;
        const active = isActive(job.status);
        const rerunReason = deleting ? "删除尚未完成，请重试删除。" : active ? "任务处理中，结束后可重新运行。" : running ? "已有任务正在处理，请等待完成。" : job.can_rerun === false ? job.rerun_unavailable_reason || "此记录无法按原参数重新运行，请新建分析。" : null;
        return <tr className="history-row" key={job.id}>
          <td><span className="company-name">{codes.map(code => companyName(code, job.spec.company_names) ?? code).join(" · ")}{job.spec.company_codes.length > 2 ? ` 等 ${job.spec.company_codes.length} 家` : ""}</span>{namedCodes.length > 0 && <span className="table-meta font-mono">{namedCodes.join(" · ")}</span>}<span className="table-meta">批次 {job.id.slice(0, 8)}</span></td>
          <td className="history-scope"><span>{job.spec.years.join("、")}</span><span className="table-meta">{job.spec.report_types.map(type => REPORT_LABELS[type] ?? type).join(" / ")} · {job.progress.total} 份</span></td>
          <td><Chip tone={deleting ? "warn" : job.status === "error" ? "danger" : active ? "accent" : job.status === "done" ? "success" : "neutral"} dot>{deleting ? "删除未完成" : STATUS_LABELS[job.status]}</Chip><span className="table-meta">{job.progress.done} / {job.progress.total} 已处理</span></td>
          <td className="history-time font-mono text-xs">{formatDate(job.updated_at)}</td>
          <td className="history-controls"><div className="history-actions">
            <Button size="sm" variant="ghost" disabled={disabled || deleting} onClick={() => void run(job, "open")}><Icon name="file" size={15} />{busy?.id === job.id && busy.action === "open" ? "读取中…" : "查看"}</Button>
            {job.download_available && <Button size="sm" disabled={disabled || deleting} onClick={() => void run(job, "download")}><Icon name="download" size={15} />{busy?.id === job.id && busy.action === "download" ? "下载中…" : "下载"}</Button>}
            <Button size="sm" disabled={disabled || !!rerunReason} title={rerunReason ?? "按原参数创建新任务，保留本条记录"} onClick={() => void run(job, "rerun")}><Icon name="rerun" size={15} />{busy?.id === job.id && busy.action === "rerun" ? "创建中…" : "重新运行"}</Button>
            <Button size="sm" variant="danger-ghost" disabled={disabled || active} title={active ? "任务处理中，结束后可删除。" : undefined} onClick={event => { deleteTrigger.current = event.currentTarget; setDeleteTarget(job); setDeleteError(null); }}><Icon name="trash" size={15} />{deleting ? "重试删除" : "删除"}</Button>
          </div>{rerunReason && <span className="table-meta history-action-note">{rerunReason}</span>}{job.status === "done" && !deleting && <span className={`table-meta ${artifact.warning ? "text-amber-800" : ""}`} title={artifact.message}>{artifact.label}</span>}</td>
        </tr>;
      })}
      {!loading && data && data.items.length > 0 && !rows.length && <tr><td colSpan={5}>
        <div className="workspace-empty">
          <h3>本页没有匹配的记录</h3>
          <p>可换个关键词，或翻页后再搜索。</p>
          <button className="text-action mt-3" onClick={() => setQuery("")}>清除筛选</button>
        </div>
      </td></tr>}
      {!loading && data && !data.items.length && <tr><td colSpan={5}><div className="workspace-empty"><img alt="" src="/art/archive.jpg" width="600" height="400" /><h3>还没有分析记录</h3><p>开始第一批年报分析，处理状态会自动保存到这里。</p><a className="text-action mt-3" href="#/">开始研究 →</a></div></td></tr>}
    </tbody></table></div>
    <div className="history-footer"><span>{data ? `${data.total} 个研究批次` : "任务历史"}</span><div className="flex items-center gap-3"><Button size="sm" disabled={disabled || offset === 0} onClick={() => page(Math.max(0, offset - 20))}>上一页</Button><span>第 {Math.floor(offset / 20) + 1} 页</span><Button size="sm" disabled={disabled || !data || offset + data.items.length >= data.total} onClick={() => page(offset + 20)}>下一页</Button></div></div>
    <p className="border-t border-border px-5 py-3 text-xs leading-relaxed text-fg-3">重新运行会保留原记录。标记“云端已保存”的附件可在服务重启后下载。删除会同时清理记录及附件，无法恢复。</p>
    <dialog ref={dialog} className="account-dialog" aria-labelledby={titleId} aria-describedby={descriptionId} onCancel={event => { event.preventDefault(); closeDelete(); }} onClick={event => { if (event.target === event.currentTarget) closeDelete(); }}>
      <div className="account-content">
        <h2 id={titleId} className="text-lg font-semibold">删除这条分析记录？</h2>
        <div id={descriptionId} className="mt-4 text-sm leading-relaxed text-fg-2">
          {deleteTarget && <><p className="font-medium text-fg">{deleteTarget.spec.company_codes.map(code => companyName(code, deleteTarget.spec.company_names) ? `${companyName(code, deleteTarget.spec.company_names)}（${code}）` : code).join("、")}</p><p className="mt-2">{deleteTarget.spec.years.join("、")} · {deleteTarget.spec.report_types.map(type => REPORT_LABELS[type] ?? type).join(" / ")}</p></>}
          <p className="mt-4">这条记录及其结果附件将永久删除，无法恢复。其他研究记录和自选公司不受影响。</p>
        </div>
        {deleteError && <p role="alert" className="inline-error mt-4">{deleteError}</p>}
        <div className="mt-6 flex flex-wrap justify-end gap-2"><Button ref={cancelButton} disabled={busy !== null} onClick={() => closeDelete()}>取消</Button><Button variant="danger-ghost" disabled={busy !== null} onClick={() => void confirmDelete()}>{busy?.action === "delete" ? "删除中…" : deleteError ? "重试删除" : "删除记录及附件"}</Button></div>
      </div>
    </dialog>
  </section>;
}
