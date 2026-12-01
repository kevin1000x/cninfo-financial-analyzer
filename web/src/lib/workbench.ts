import type { CreateJobRequest, JobSnapshot, JobStatus, ReportTask, TaskProgress } from "./types";
import { parseStockCodes, type Stock } from "./stocks";

export const REPORT_LABELS: Record<string, string> = { annual: "年报", semi_annual: "半年报", quarterly: "季报" };
export const STATUS_LABELS: Record<JobStatus, string> = { pending: "等待中", running: "处理中", done: "已完成", error: "失败", cancelled: "已取消", interrupted: "已中断" };
export const TASK_LABELS: Record<ReportTask["status"], string> = { pending: "等待中", running: "处理中", done: "已完成", error: "失败", skipped: "已跳过" };

export function companyName(code: string, names?: Record<string, string>): string | undefined {
  const name = names?.[code]?.trim();
  return name && name !== code ? name : undefined;
}

export function artifactPresentation(job: JobSnapshot) {
  if (job.artifact_status === "pending") return { label: "正在保存附件…", message: "结果文件正在保存到云端，请稍后刷新确认。", refresh: true, warning: false };
  if (job.artifact_status === "failed") return { label: "附件保存失败", message: job.download_available ? "结果尚未保存到云端，请及时下载当前文件，也可刷新状态重试保存。" : "结果未能保存到云端，当前无法下载。请刷新状态重试。", refresh: true, warning: true };
  if (job.artifact_status === "missing") return { label: "附件已缺失", message: "这条记录的结果文件已缺失。历史仍保留，可重新运行分析。", refresh: false, warning: false };
  if (job.artifact_status === "stored" && job.artifact_durable) return job.download_available
    ? { label: "云端已保存", message: "结果文件已保存到云端，可从历史记录下载。", refresh: false, warning: false }
    : { label: "附件暂不可用", message: "云端附件当前无法读取，请稍后刷新状态。", refresh: true, warning: false };
  if (job.download_available) return { label: "尚未确认云端保存", message: "结果尚未确认保存到云端，请及时下载当前文件。", refresh: true, warning: false };
  if (job.artifact_status === "none") return { label: "未生成附件", message: "该批次未生成结果文件。", refresh: false, warning: false };
  return { label: "附件不可用", message: "该批次已完成，结果文件当前不可用。历史记录仍保留，可重新运行分析。", refresh: false, warning: false };
}

export interface AnalysisDraft {
  stocks: Stock[];
  codesText: string;
  yearStart: number;
  yearEnd: number;
  reportType: string;
  tni: boolean;
}

export function initialDraft(): AnalysisDraft {
  const year = new Date().getFullYear();
  return { stocks: [], codesText: "", yearStart: year - 3, yearEnd: year - 1, reportType: "annual", tni: false };
}

export function deriveDraft(draft: AnalysisDraft) {
  const parsed = parseStockCodes(draft.codesText);
  const codes = [...new Set([...draft.stocks.map(stock => stock.code), ...parsed.valid])];
  const unsupported = codes.filter(code => /^(?:4|8|92)/.test(code) || !/^[02369]\d{5}$/.test(code));
  const yearError = !Number.isInteger(draft.yearStart) || !Number.isInteger(draft.yearEnd) || draft.yearStart < 1990 || draft.yearEnd > new Date().getFullYear() + 1
    ? "请填写有效报告年份。" : draft.yearStart > draft.yearEnd ? "起始年份不能晚于结束年份。" : null;
  const years = yearError ? [] : Array.from({ length: draft.yearEnd - draft.yearStart + 1 }, (_, index) => draft.yearStart + index);
  const total = codes.length * years.length;
  const error = parsed.invalid.length ? `不是六位代码：${parsed.invalid.slice(0, 3).join("、")}`
    : unsupported.length ? `暂不支持这些市场代码：${unsupported.slice(0, 3).join("、")}`
    : yearError ?? (total > 100 ? "每批最多 100 份报告，请缩小公司或年份范围。" : null);
  const request: CreateJobRequest = { company_codes: codes, years, report_types: [draft.reportType], financial_data_source: draft.tni ? "akshare" : "none" };
  const items: ReportTask[] = error ? [] : codes.flatMap(code => years.map(year => ({ code, year, report_type: draft.reportType, status: "pending" as const, stage: "" })));
  return { codes, years, total, error, request, items };
}

export function isActive(status: JobStatus) { return status === "pending" || status === "running"; }
export function progressPercent(progress?: TaskProgress): number {
  return progress?.total ? Math.max(0, Math.min(100, Math.round(progress.done / progress.total * 100))) : 0;
}
export function formatDate(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false });
}
