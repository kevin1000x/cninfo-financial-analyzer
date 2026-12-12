import { Icon } from "./Icon";
import type { JobSnapshot } from "@/lib/types";
import { companyName, REPORT_LABELS } from "@/lib/workbench";

// A saved batch can contain disjoint years and several report types. Render
// its actual specification instead of forcing it into the new-batch form.
export function TaskConfiguration({ spec }: { spec: JobSnapshot["spec"] }) {
  const total = spec.company_codes.length * spec.years.length * spec.report_types.length;
  const hasMetrics = spec.rerun_safe === false || !!spec.financial_data_csv || spec.financial_data_source === "akshare";
  const metricsKnown = hasMetrics || (spec.financial_data_source === "none" && spec.financial_data_csv === null);
  const financialSource = spec.rerun_safe === false ? "原财务数据文件（未保存）" : spec.financial_data_csv ? "已配置财务数据文件" : "AKShare 年度财务数据";
  return <section className="workbench-panel configuration-panel" aria-label="当前任务配置">
    <div className="panel-heading"><h2><Icon name="settings" size={19} />当前任务配置</h2><span className="eyebrow">本批次 · 只读</span></div>
    <dl className="space-y-5">
      <div><dt className="field-label"><span>分析公司</span><span>{spec.company_codes.length} 家</span></dt><dd><ul className="flex flex-wrap gap-2">{spec.company_codes.map(code => {
        const name = companyName(code, spec.company_names);
        return <li key={code} className="rounded border border-border bg-surface-2 px-3 py-2 text-sm"><span className="font-medium">{name ?? code}</span>{name && <span className="mt-1 block font-mono text-xs text-fg-3">{code}</span>}</li>;
      })}</ul></dd></div>
      <div><dt className="field-label"><span>报告期</span><span>{spec.years.length} 年</span></dt><dd className="flex flex-wrap gap-2">{spec.years.map(year => <span key={year} className="rounded border border-border bg-surface-2 px-3 py-2 font-mono text-sm">{year}</span>)}</dd></div>
      <div><dt className="field-label"><span>报告类型</span><span>{spec.report_types.length} 类</span></dt><dd className="flex flex-wrap gap-2">{spec.report_types.map(type => <span key={type} className="rounded border border-border bg-surface-2 px-3 py-2 text-sm">{REPORT_LABELS[type] ?? type}</span>)}</dd></div>
      <div><dt className="field-label"><span>分析内容</span></dt><dd className="space-y-2 text-sm leading-relaxed"><p>情感与可读性</p><p>{hasMetrics ? "包含财务指标（TNI 创新度）" : metricsKnown ? "不含财务指标" : "是否附财务指标未记录"}</p>{hasMetrics && <p className="text-xs text-fg-3">数据来源：{financialSource}</p>}</dd></div>
    </dl>
    <div className="configuration-submit"><p><strong>{spec.company_codes.length}</strong> 家公司 <span>×</span> <strong>{spec.years.length}</strong> 年 <span>×</span> <strong>{spec.report_types.length}</strong> 类报告<br /><span className="text-fg-3">共 <strong>{total}</strong> 份报告</span></p></div>
    <p className="scope-note">本批次配置不可编辑；任务结束后，点击“新分析”可返回你的草稿。</p>
  </section>;
}
