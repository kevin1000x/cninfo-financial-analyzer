import { VerdictList } from "@/components/VerdictList";
import type { VerifyReport } from "@/lib/auditApi";

/*
 * The signature element of the audit view. Two things this card has to show:
 * all five counts are always present (a missing chip and a zero differ), and
 * 核不了 / 不是可核声明 stay NEUTRAL — they are correct outcomes, not errors.
 *
 * Numeric claims use the synthetic fixture codes (TEST-A) on purpose: a
 * preview must not assert anything about a real company's reported figures.
 */

const mixed: VerifyReport = {
  text: "",
  read_as: "STATEMENT",
  answer: null,
  counts: {
    CONSISTENT: 1,
    INCONSISTENT: 1,
    AMBIGUOUS_BASIS: 0,
    NOT_COVERED: 1,
    NOT_CHECKABLE: 1,
  },
  claims: [
    {
      text: "TEST-A 2023 年的资产负债率是 41.2%。",
      verdict: "CONSISTENT",
      verdict_meaning: "与年报口径算出的数一致",
      asked: "TEST-A 2023 资产负债率",
      stated_value: "41.2%",
      stated_text: "41.2%",
      reason: "按夹具年报的总负债 / 总资产算得 41.2%，与声明一致。",
      inherited: null,
      answer: null,
    },
    {
      text: "同期经营活动现金流净额 18.4 亿元。",
      verdict: "INCONSISTENT",
      verdict_meaning: "年报数据不支持这个说法",
      asked: "TEST-A 2023 经营活动现金流净额",
      stated_value: "18.4 亿元",
      stated_text: "18.4 亿元",
      reason: "夹具年报现金流量表记 12.7 亿元，与声明的 18.4 亿元不符。",
      inherited: "主体 TEST-A、期间 2023 年 承自前一句",
      answer: null,
    },
    {
      text: "DEMO-A 2021 年的研发费用率高于同业。",
      verdict: "NOT_COVERED",
      verdict_meaning: "这家公司的这个年度不在覆盖范围内",
      asked: null,
      stated_value: null,
      stated_text: null,
      reason: "覆盖清单里 DEMO-A 只有 2022、2023 两个年度。",
      inherited: null,
      answer: null,
    },
    {
      text: "这家公司的治理结构值得肯定。",
      verdict: "NOT_CHECKABLE",
      verdict_meaning: "没有可核的数值",
      asked: null,
      stated_value: null,
      stated_text: null,
      reason: "没有一个能对上指标的数值，无法判定。",
      inherited: null,
      answer: null,
    },
  ],
};

const finding: VerifyReport = {
  text: "",
  read_as: "STATEMENT",
  answer: null,
  counts: {
    CONSISTENT: 0,
    INCONSISTENT: 1,
    AMBIGUOUS_BASIS: 1,
    NOT_COVERED: 0,
    NOT_CHECKABLE: 0,
  },
  claims: [
    {
      text: "TEST-B 2023 年净利率 22.5%，较上年提升 4 个百分点。",
      verdict: "INCONSISTENT",
      verdict_meaning: "年报数据不支持这个说法",
      asked: "TEST-B 2023 净利率",
      stated_value: "22.5%",
      stated_text: "22.5%",
      reason: "夹具年报算得 17.9%；差 4.6 个百分点，不在四舍五入范围内。",
      inherited: null,
      answer: null,
    },
    {
      text: "毛利率也创了新高。",
      verdict: "AMBIGUOUS_BASIS",
      verdict_meaning: "口径没说清，换个口径结论会变",
      asked: "TEST-B 2023 毛利率",
      stated_value: null,
      stated_text: "创了新高",
      reason: "「新高」没有给比较区间，按三年与按上市以来结论不同。",
      inherited: "主体 TEST-B、期间 2023 年 承自前一句",
      answer: null,
    },
  ],
};

export function MixedReport() {
  return <VerdictList report={mixed} />;
}

export function InconsistentFinding() {
  return <VerdictList report={finding} />;
}
