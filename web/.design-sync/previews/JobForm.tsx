import { JobForm } from "@/components/JobForm";

/*
 * The batch view's entry point: 股票代码 × 年份 × 报告类型, plus the AKShare
 * financial-data switch. It manages its own field state, so a cell only needs
 * the two callbacks.
 */

export function Default() {
  return <JobForm onSubmit={() => {}} disabled={false} />;
}

export function Submitting() {
  return <JobForm onSubmit={() => {}} disabled />;
}
