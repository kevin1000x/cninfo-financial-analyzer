import { Icon } from "./Icon";
import { useState } from "react";
import type { CreateJobRequest } from "@/lib/types";
import type { AnalysisDraft } from "@/lib/workbench";
import { deriveDraft, REPORT_LABELS } from "@/lib/workbench";
import { Button } from "./ui";
import { StockPicker } from "./StockPicker";
import { WatchlistPanel } from "./WatchlistPanel";

interface Props {
  draft: AnalysisDraft;
  onChange(draft: AnalysisDraft): void;
  onSubmit(request: CreateJobRequest): Promise<void>;
  canRun: boolean;
  disabled?: boolean;
  onAuthRequest(): void;
}

// Intent: a researcher assembles a batch before committing compute. Company
// selection leads; paper surfaces, 20px groups, and one green action keep the
// control column dense. Every count below comes from the current configuration.
export function JobForm({ draft, onChange, onSubmit, canRun, disabled, onAuthRequest }: Props) {
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const derived = deriveDraft(draft);
  const update = (patch: Partial<AnalysisDraft>) => onChange({ ...draft, ...patch });
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!canRun) { onAuthRequest(); return; }
    if (disabled || submitting || derived.error || !derived.total) return;
    setSubmitting(true); setError(null);
    try { await onSubmit(derived.request); }
    catch (err) { setError(err instanceof Error ? err.message : "提交失败，请重试。"); }
    finally { setSubmitting(false); }
  }
  return <form onSubmit={submit} className="workbench-panel configuration-panel" aria-label="分析配置">
    <div className="panel-heading"><h2><Icon name="settings" size={19} />选择公司</h2><span className="eyebrow">分析配置</span></div>
    <fieldset disabled={disabled || submitting} className="min-w-0 space-y-5 border-0 p-0">
      <StockPicker selected={draft.stocks} onChange={stocks => update({ stocks })} />
      <details className="batch-input">
        <summary>批量粘贴股票代码 <span>支持逗号、空格与换行</span></summary>
        <label className="mt-3 block text-xs text-fg-2" htmlFor="batch-codes">六位沪深股票代码</label>
        <textarea id="batch-codes" name="company-codes" autoComplete="off" value={draft.codesText} onChange={event => update({ codesText: event.target.value })} rows={3} className="field-input mt-2 resize-y font-mono" placeholder="600519 600309" spellCheck={false} />
      </details>
      <WatchlistPanel selected={draft.stocks} onSelect={stock => { if (!draft.stocks.some(item => item.code === stock.code)) update({ stocks: [...draft.stocks, stock] }); }} onAuthRequest={onAuthRequest} />
      <div className="field-group">
        <div className="field-label"><span>报告期</span><span>{derived.years.length} 年</span></div>
        <div className="year-range">
          <label><span className="sr-only">起始年份</span><input type="number" name="report-year" autoComplete="off" inputMode="numeric" className="field-input font-mono" min={1990} max={new Date().getFullYear() + 1} value={draft.yearStart || ""} onChange={event => update({ yearStart: Number(event.target.value) })} /></label>
          <span aria-hidden="true">—</span>
          <label><span className="sr-only">结束年份</span><input type="number" name="report-year" autoComplete="off" inputMode="numeric" className="field-input font-mono" min={1990} max={new Date().getFullYear() + 1} value={draft.yearEnd || ""} onChange={event => update({ yearEnd: Number(event.target.value) })} /></label>
        </div>
      </div>
      <fieldset className="field-group"><legend className="mb-2 text-sm font-semibold">报告类型</legend><div className="segmented-control">{Object.entries(REPORT_LABELS).map(([value, label]) => <button type="button" key={value} aria-pressed={draft.reportType === value} onClick={() => update({ reportType: value })}>{label}</button>)}</div></fieldset>
      <fieldset className="field-group"><legend className="mb-2 text-sm font-semibold">分析内容</legend>
        <label className="analysis-option"><input type="checkbox" checked disabled /><span>情感与可读性<span className="option-note">标准分析</span></span></label>
        <label className="analysis-option"><input type="checkbox" checked={draft.tni} onChange={event => update({ tni: event.target.checked })} /><span>TNI 创新度<span className="option-note">可选</span></span></label>
        {draft.tni && <p className="mt-1 text-xs leading-relaxed text-fg-3">自动获取年度财务数据；首次计算可能较慢，缺失数据会在结果中保留为空。</p>}
      </fieldset>
    </fieldset>
    {derived.error && <p role="alert" className="inline-error">{derived.error}</p>}
    <div className="configuration-submit">
      <p><strong>{derived.codes.length}</strong> 家公司 <span>×</span> <strong>{derived.years.length}</strong> 年<br /><span className="text-fg-3">共 <strong>{derived.total}</strong> 份报告</span></p>
      <Button type="submit" variant="primary" disabled={submitting || disabled || (canRun && (!derived.total || !!derived.error))}>{submitting ? "提交中…" : "开始分析"}<Icon name="arrowRight" /></Button>
    </div>
    {error && <p role="alert" className="inline-error">{error}</p>}
    {disabled && <p role="status" className="text-xs text-fg-3">当前批次处理中，结束后可以开始新的分析。</p>}
    <p className="scope-note"><Icon name="info" size={15} /> 分析覆盖与核查覆盖独立；可核查范围以已核对数据为准。</p>
  </form>;
}
