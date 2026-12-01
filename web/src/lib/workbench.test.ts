import { describe, expect, it } from "vitest";
import { deriveDraft, initialDraft, progressPercent } from "./workbench";

describe("research batch validation", () => {
  it("combines selected companies and pasted codes without duplicate reports", () => {
    const result = deriveDraft({ ...initialDraft(), stocks: [{ code: "600519", name: "贵州茅台", market: "SH" }], codesText: "600519，600309", yearStart: 2023, yearEnd: 2024 });
    expect(result.total).toBe(4);
    expect(result.request.company_codes).toEqual(["600519", "600309"]);
    expect(result.items.every(item => item.status === "pending" && item.stage === "")).toBe(true);
    expect(result.request.financial_data_source).toBe("none");
  });
  it("rejects unsupported markets and invalid ranges before producing a runnable preview", () => {
    expect(deriveDraft({ ...initialDraft(), codesText: "920001" }).error).toMatch("暂不支持");
    const reverse = deriveDraft({ ...initialDraft(), codesText: "600519", yearStart: 2025, yearEnd: 2023 });
    expect(reverse.items).toEqual([]);
    expect(reverse.error).toMatch("起始年份");
    expect(deriveDraft({ ...initialDraft(), codesText: "600519", yearStart: 1990, yearEnd: 2100 }).items).toEqual([]);
  });
  it("counts processed reports without turning failure into success", () => {
    expect(progressPercent({ done: 3, total: 3, succeeded: 1, failed: 1, items: [] })).toBe(100);
    expect(progressPercent(undefined)).toBe(0);
  });
});
