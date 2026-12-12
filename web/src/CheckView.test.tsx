// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { CheckView } from "./CheckView";
import { getCoverage, verify, type VerifyResponse } from "@/lib/auditApi";

vi.mock("@/lib/auditApi", async importOriginal => ({
  ...await importOriginal<typeof import("@/lib/auditApi")>(),
  getCoverage: vi.fn(),
  verify: vi.fn(),
}));

const report: VerifyResponse = {
  report: {
    text: "600519 2023 年的资产负债率是多少？",
    read_as: "QUESTION",
    claims: [],
    counts: { CONSISTENT: 0, INCONSISTENT: 0, AMBIGUOUS_BASIS: 0, NOT_COVERED: 0, NOT_CHECKABLE: 0 },
    answer: null,
  },
  page: "  报表原文\n    字段与数值\n\n  SHA-256\n",
};

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(getCoverage).mockResolvedValue({
    notice: "仅覆盖以下年报。",
    counts: { real: 1, synthetic: 0, total: 1 },
    rows: [{ nature: "real", fixture_id: "example", stock_code: "600519", short_name: "贵州茅台", fiscal_year: 2023 }],
  });
});
afterEach(cleanup);

it("retries coverage and focuses a picked example without submitting it", async () => {
  const user = userEvent.setup();
  vi.mocked(getCoverage).mockRejectedValueOnce(new Error("读取超时"));
  render(<CheckView />);
  await user.click(await screen.findByRole("button", { name: "重新读取覆盖清单" }));
  await user.click(await screen.findByRole("button", { name: /把 贵州茅台/ }));
  const input = screen.getByRole("textbox", { name: "财报结论或问题" });
  expect(document.activeElement).toBe(input);
  expect((input as HTMLTextAreaElement).value).toBe(report.report.text);
  expect(getCoverage).toHaveBeenCalledTimes(2);
  expect(verify).not.toHaveBeenCalled();
});

it("enforces UTF-8 limits and ignores shortcut repeats or input method composition", async () => {
  vi.mocked(verify).mockResolvedValue(report);
  render(<CheckView />);
  await screen.findByText("仅覆盖以下年报。");
  const input = screen.getByRole("textbox");
  fireEvent.click(screen.getByRole("button", { name: "开始核查" }));
  expect(document.activeElement).toBe(input);
  expect(input.getAttribute("aria-invalid")).toBe("true");
  fireEvent.change(input, { target: { value: "核".repeat(2667) } });
  expect(screen.getByText("8001 / 8000 字节")).toBeTruthy();
  fireEvent.keyDown(input, { key: "Enter", ctrlKey: true });
  const text = "核".repeat(2666) + "12";
  fireEvent.change(input, { target: { value: text } });
  fireEvent.keyDown(input, { key: "Enter", ctrlKey: true, isComposing: true });
  fireEvent.keyDown(input, { key: "Enter", ctrlKey: true, repeat: true });
  expect(verify).not.toHaveBeenCalled();
  fireEvent.keyDown(input, { key: "Enter", metaKey: true });
  await screen.findByText("一个提问");
  expect(verify).toHaveBeenCalledExactlyOnceWith(text, expect.any(AbortSignal));
});

it("locks examples during verification, preserves evidence verbatim and clears stale results on edit", async () => {
  const user = userEvent.setup();
  let complete!: (value: VerifyResponse) => void;
  vi.mocked(verify).mockReturnValue(new Promise(resolve => { complete = resolve; }));
  render(<CheckView />);
  const example = await screen.findByRole("button", { name: /把 贵州茅台/ });
  await user.click(example);
  const input = screen.getByRole("textbox");
  fireEvent.keyDown(input, { key: "Enter", ctrlKey: true });
  expect(example.matches(":disabled")).toBe(true);
  expect(input.matches(":disabled")).toBe(true);
  await act(async () => complete(report));
  expect(screen.getByRole("region", { name: "核查报告原文" }).textContent).toBe(report.page);
  await user.type(input, "更改");
  expect(screen.queryByRole("article")).toBeNull();
});

it("keeps an uncovered claim distinct from a failed request and renders evidence in order", async () => {
  const user = userEvent.setup();
  const claim = {
    text: "测试公司 2025 年的收入为 10 亿元。",
    verdict: "NOT_COVERED" as const,
    verdict_meaning: "核不了",
    asked: null,
    stated_value: null,
    stated_text: null,
    reason: "这家公司暂未覆盖。",
    inherited: "期间承自前一句",
    answer: null,
  };
  vi.mocked(verify).mockRejectedValueOnce(new Error("请求中断")).mockResolvedValueOnce({
    ...report,
    model_note: "服务备注",
    report: {
      ...report.report,
      read_as: "STATEMENT",
      text: claim.text,
      claims: [claim],
      counts: { ...report.report.counts, NOT_COVERED: 1 },
    },
  });
  render(<CheckView />);
  await screen.findByText("仅覆盖以下年报。");
  const input = screen.getByRole("textbox");
  const submit = screen.getByRole("button", { name: "开始核查" });
  await user.type(input, claim.text);
  await user.click(submit);
  await screen.findByRole("alert");
  expect((input as HTMLTextAreaElement).value).toBe(claim.text);
  await user.click(submit);
  const article = await screen.findByRole("article");
  expect(screen.queryByRole("alert")).toBeNull();
  expect(article.textContent).toContain("核不了 1");
  expect(article.textContent).toContain(claim.reason);
  const parts = ["待核声明", "服务备注", claim.text, claim.inherited, report.page];
  const positions = parts.map(part => article.textContent!.indexOf(part));
  expect(positions.every((pos, i) => pos >= 0 && (!i || pos > positions[i - 1]))).toBe(true);
});
