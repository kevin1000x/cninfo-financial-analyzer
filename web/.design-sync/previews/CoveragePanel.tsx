import { CoveragePanel } from "@/components/CoveragePanel";
import type { Coverage } from "@/lib/auditApi";

/*
 * Scope before input. The panel's whole job is that real annual reports and
 * synthetic fixtures never look alike — real rows get a solid border and a
 * 简称; synthetic rows are dashed, amber, and deliberately name no company.
 * All identifiers and company names here are fictional.
 */

const coverage: Coverage = {
  notice:
    "界面演示：下列公司、代码和覆盖条目均为虚构示例，用于对比两种展示状态。",
  counts: { real: 3, synthetic: 3, total: 6 },
  rows: [
    { nature: "real", fixture_id: "r-DEMO-A-2023", stock_code: "DEMO-A", fiscal_year: 2023, short_name: "示例公司甲" },
    { nature: "real", fixture_id: "r-DEMO-A-2022", stock_code: "DEMO-A", fiscal_year: 2022, short_name: "示例公司甲" },
    { nature: "real", fixture_id: "r-DEMO-B-2023", stock_code: "DEMO-B", fiscal_year: 2023, short_name: "示例公司乙" },
    { nature: "synthetic", fixture_id: "s-TEST-A-2023", stock_code: "TEST-A", fiscal_year: 2023, short_name: "" },
    { nature: "synthetic", fixture_id: "s-TEST-A-2022", stock_code: "TEST-A", fiscal_year: 2022, short_name: "" },
    { nature: "synthetic", fixture_id: "s-TEST-B-2023", stock_code: "TEST-B", fiscal_year: 2023, short_name: "" },
  ],
};

export function RealAndSynthetic() {
  return <CoveragePanel coverage={coverage} error={null} onPick={() => {}} />;
}

export function Loading() {
  return <CoveragePanel coverage={null} error={null} onPick={() => {}} />;
}

export function Unavailable() {
  return (
    <CoveragePanel
      coverage={null}
      error="HTTP 503 —— 覆盖清单服务暂时取不到"
      onPick={() => {}}
    />
  );
}
