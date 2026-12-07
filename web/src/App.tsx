import { useCallback, useEffect, useState } from "react";
import { authRequired } from "@/lib/auth";
import { useAuth } from "@/lib/authContext";
import { AuthDialog } from "@/components/AuthPanel";
import { CheckView } from "@/CheckView";
import { JobForm } from "@/components/JobForm";
import { TaskConfiguration } from "@/components/TaskConfiguration";
import { StreamView } from "@/components/StreamView";
import { HistoryView } from "@/components/HistoryView";
import { Button, Logomark } from "@/components/ui";
import { createJob, getJob, rerunJob } from "@/lib/api";
import { loadActiveJobId, saveActiveJobId } from "@/lib/jobStore";
import { deriveDraft, initialDraft, isActive, type AnalysisDraft } from "@/lib/workbench";
import type { CreateJobRequest, CreateJobResponse, JobSnapshot, JobSummary } from "@/lib/types";

type View = "batch" | "audit" | "history";
const VIEWS: Array<{ id: View; label: string; href: string }> = [
  { id: "batch", label: "年报分析", href: "#/" },
  { id: "audit", label: "财报核查", href: "#/audit" },
  { id: "history", label: "我的记录", href: "#/history" },
];
function readHash(): View {
  const value = window.location.hash.replace(/^#\/?/, "");
  return value === "audit" || value === "history" ? value : "batch";
}

function pendingSnapshot(response: CreateJobResponse, spec: JobSnapshot["spec"]): JobSnapshot {
  return { id: response.job_id, status: response.status, started_at: null, finished_at: null, error: null, result_path: null, history_length: 0, spec, progress: { done: 0, total: spec.company_codes.length * spec.years.length * spec.report_types.length, succeeded: 0, failed: 0, items: spec.company_codes.flatMap(code => spec.years.flatMap(year => spec.report_types.map(report_type => ({ code, year, report_type, status: "pending" as const, stage: "pending" })))) } };
}

// Intent: an annual-report research workbench. A 420px configuration column
// serves the report ledger; the green action and charcoal log create hierarchy.
// The same paper canvas, 20px panel padding and fine borders connect all views.
function Workbench({ draft, setDraft, onAuthRequest }: { draft: AnalysisDraft; setDraft(draft: AnalysisDraft): void; onAuthRequest(): void }) {
  const { session } = useAuth();
  const owner = session?.user.id ?? "legacy";
  const canRun = !authRequired || !!session;
  const [view, setView] = useState<View>(readHash);
  const [job, setJob] = useState<JobSnapshot | null>(null);
  const [active, setActive] = useState(false);
  const [restoring, setRestoring] = useState(() => canRun && !!loadActiveJobId(owner));
  const [restoreError, setRestoreError] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  const derived = deriveDraft(draft);
  useEffect(() => {
    const onHash = () => setView(readHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  useEffect(() => {
    const stored = canRun ? loadActiveJobId(owner) : null;
    if (!stored) return;
    const controller = new AbortController();
    void getJob(stored, controller.signal).then(snapshot => {
      if (!controller.signal.aborted && loadActiveJobId(owner) === stored) {
        if (snapshot.deletion_pending) {
          saveActiveJobId(null, owner); setJob(null); setActive(false);
          setRestoreError("这条记录的删除尚未完成，请到“我的记录”重试删除。");
        } else { setJob(snapshot); setActive(isActive(snapshot.status)); setRestoreError(null); }
      }
    }).catch(err => {
      if (!controller.signal.aborted && loadActiveJobId(owner) === stored) setRestoreError(err instanceof Error ? err.message : "暂时无法恢复任务，请稍后重试。");
    }).finally(() => { if (!controller.signal.aborted) setRestoring(false); });
    return () => controller.abort();
  }, [owner, canRun, reload]);
  const submit = useCallback(async (request: CreateJobRequest) => {
    const response = await createJob(request);
    saveActiveJobId(response.job_id, owner);
    // Keep selected catalogue labels in the initial view. The server owns the
    // saved name snapshot and replaces this transient view on the next read.
    const company_names = Object.fromEntries(draft.stocks.filter(stock => request.company_codes.includes(stock.code)).map(stock => [stock.code, stock.name]));
    setJob(pendingSnapshot(response, { ...request, company_names, financial_data_csv: request.financial_data_csv ?? null }));
    setActive(true); setRestoreError(null);
  }, [owner, draft.stocks]);
  const terminal = useCallback(() => setActive(false), []);
  function reset() { saveActiveJobId(null, owner); setJob(null); setActive(false); setRestoreError(null); }
  async function openHistory(summary: JobSummary) {
    const snapshot = await getJob(summary.id);
    if (snapshot.deletion_pending) throw new Error("这条记录的删除尚未完成，请刷新列表后重试删除。");
    saveActiveJobId(snapshot.id, owner);
    setJob(snapshot); setActive(isActive(snapshot.status)); setRestoreError(null);
    window.location.hash = "/";
  }
  async function rerunHistory(summary: JobSummary) {
    const response = await rerunJob(summary.id);
    // A successful POST already created the job. Enter it immediately rather
    // than letting a follow-up GET failure invite a duplicate rerun.
    saveActiveJobId(response.job_id, owner);
    setJob(pendingSnapshot(response, summary.spec));
    setActive(isActive(response.status)); setRestoring(false); setRestoreError(null);
    window.location.hash = "/";
  }
  function deletedHistory(id: string) {
    const wasStored = loadActiveJobId(owner) === id;
    if (wasStored) { saveActiveJobId(null, owner); setReload(value => value + 1); }
    if (job?.id === id || wasStored) { setJob(null); setActive(false); setRestoring(false); setRestoreError(null); }
  }
  return <div className="application-shell"><a className="skip-link" href="#main-content" onClick={event => { event.preventDefault(); document.getElementById("main-content")?.focus(); }}>跳到工作区</a>
    <header className="app-header"><div className="app-header-inner">
      <a href="#/" className="brand" aria-label="年报分析工作台首页"><Logomark className="h-7 w-7 shrink-0" /><span>年报分析工作台</span><small>CNINFO / FinAudit</small></a>
      <nav aria-label="工作台导航">{VIEWS.map(item => <a key={item.id} href={item.href} aria-current={view === item.id ? "page" : undefined}>{item.label}</a>)}</nav>
      <button type="button" className="account-trigger" onClick={onAuthRequest}>{session ? <><span className="account-avatar">{(session.user.email ?? "研").slice(0, 1).toUpperCase()}</span><span>我的账户</span></> : <><span>登录</span><span className="text-fg-4">/</span><span>注册</span></>}</button>
    </div></header>
    <main id="main-content" tabIndex={-1} className="workbench-main">
      {view === "batch" && <>
        <section className="page-heading"><div><p className="page-kicker">研究工作台 <span>/</span> 年报分析</p><h1>{job ? "年报分析任务" : "新建年报分析"}</h1><p>找到公司，选择报告期，跟踪分析进度。</p></div><span className="source-badge"><span />巨潮资讯 · 真实公告</span></section>
        <div className="workbench-grid">
          {job ? <TaskConfiguration spec={job.spec} /> : <JobForm draft={draft} onChange={setDraft} onSubmit={submit} canRun={canRun} disabled={active || restoring} onAuthRequest={onAuthRequest} />}
          <div className="min-w-0">{restoring ? <div className="workbench-panel workspace-loading" role="status">正在恢复上次的研究任务…</div> : <>
            {restoreError && <div className="restore-notice"><p role="alert">{restoreError}</p><div className="mt-2 flex gap-2"><Button size="sm" onClick={() => { setRestoring(true); setReload(value => value + 1); }}>重试恢复</Button><Button size="sm" variant="ghost" onClick={reset}>开始新分析</Button></div></div>}
            <StreamView key={job?.id ?? "draft"} snapshot={job} preview={derived.items} stocks={draft.stocks} onTerminal={terminal} onReset={reset} />
          </>}</div>
        </div>
        <a className="audit-bridge" href="#/audit"><div><h2>财报核查</h2><p>原句 <span>→</span> 口径 <span>→</span> 原始字段 <span>→</span> 计算结果 <span>→</span> 原文位置</p></div><span className="audit-bridge-action">进入核查 <span aria-hidden="true">↗</span></span><small>仅限已有证据覆盖的公司与年份</small></a>
      </>}
      {view === "audit" && (canRun ? <div className="audit-page"><CheckView /></div> : <AccountGate title="财报核查" detail="登录后核查财报结论，查看每条结论的原始字段与计算依据。" onAuthRequest={onAuthRequest} />)}
      {view === "history" && <><section className="page-heading"><div><p className="page-kicker">研究工作台 <span>/</span> 我的记录</p><h1>继续你的研究</h1><p>每一批分析，都有迹可循。</p></div></section>{session ? <HistoryView onOpen={openHistory} onRerun={rerunHistory} onDeleted={deletedHistory} onDeletePending={deletedHistory} running={active || restoring} /> : <AccountGate title="保存每一次研究" detail="登录后，任务记录与自选公司会跟随你的研究账户保存。" onAuthRequest={onAuthRequest} />}</>}
    </main>
    <footer className="app-footer"><p>数据来源：巨潮资讯网（CNINFO）<span>·</span>分析结果仅供研究参考</p><a href="https://github.com/kevin1000x/cninfo-financial-analyzer" target="_blank" rel="noreferrer">项目与方法 ↗</a></footer>
  </div>;
}
function AccountGate({ title, detail, onAuthRequest }: { title: string; detail: string; onAuthRequest(): void }) {
  return <section className="workbench-panel account-gate"><Logomark className="mx-auto mb-5 h-10 w-10" /><h2>{title}</h2><p>{detail}</p><Button variant="primary" onClick={onAuthRequest}>登录 / 注册</Button></section>;
}
export default function SessionApp() {
  const { session, ready } = useAuth();
  const [draft, setDraft] = useState(initialDraft);
  const [authOpen, setAuthOpen] = useState(false);
  const closeAuth = useCallback(() => setAuthOpen(false), []);
  if (!ready) return <div className="workspace-loading" role="status">正在恢复研究账户…</div>;
  return <><Workbench key={session?.user.id ?? "guest"} draft={draft} setDraft={setDraft} onAuthRequest={() => setAuthOpen(true)} /><AuthDialog open={authOpen} onClose={closeAuth} /></>;
}
