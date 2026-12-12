// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { searchStocks } from "@/lib/stocks";
import { StockPicker } from "./StockPicker";

const stock = { code: "600519", name: "贵州茅台", market: "SH" };
const result = { items: [stock], total: 1, updated_at: null, stale: false };

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it.each([502, 503, 504, "network"])("retries a transient %s failure only once", async failure => {
  const fetcher = vi.fn<typeof fetch>(async () => {
    if (typeof failure === "string") throw new TypeError("Network error");
    return new Response(null, { status: failure });
  });
  vi.stubGlobal("fetch", fetcher);
  const failureCheck = expect(searchStocks("茅台")).rejects.toThrow("批量代码");
  await vi.runAllTimersAsync();
  await failureCheck;
  expect(fetcher).toHaveBeenCalledTimes(2);
  expect(fetcher.mock.calls[1][0]).toEqual(fetcher.mock.calls[0][0]);
});

it("does not replay ordinary HTTP errors or invalid JSON", async () => {
  const fetcher = vi.fn<typeof fetch>()
    .mockResolvedValueOnce(new Response(null, { status: 429 }))
    .mockResolvedValueOnce(new Response("not JSON"));
  vi.stubGlobal("fetch", fetcher);
  for (const code of ["600519", "000001"]) {
    await expect(searchStocks(code)).rejects.toThrow("批量代码");
  }
  expect(fetcher).toHaveBeenCalledTimes(2);
});

it("cancels a delayed retry when the user abandons the search", async () => {
  const fetcher = vi.fn<typeof fetch>().mockResolvedValue(new Response(null, { status: 503 }));
  vi.stubGlobal("fetch", fetcher);
  const controller = new AbortController();
  const check = expect(searchStocks("茅台", controller.signal)).rejects.toMatchObject({ name: "AbortError" });
  await vi.advanceTimersByTimeAsync(50);
  controller.abort();
  await check;
  expect(vi.getTimerCount()).toBe(0);
  expect(fetcher).toHaveBeenCalledTimes(1);
});

function pendingSearch(_: RequestInfo | URL, options?: RequestInit): Promise<Response> {
  const signal = options!.signal!;
  return new Promise((_, reject) => signal.addEventListener("abort", () => reject(signal.reason)));
}

it("aborts the previous request when typing and on Escape", async () => {
  const fetcher = vi.fn<typeof fetch>(pendingSearch);
  vi.stubGlobal("fetch", fetcher);
  render(<StockPicker selected={[]} onChange={vi.fn()} />);
  const input = screen.getByRole("combobox");
  for (const value of ["茅", "茅台"]) {
    fireEvent.change(input, { target: { value } });
    await act(() => vi.advanceTimersByTimeAsync(250));
  }
  expect(fetcher.mock.calls[0][1]?.signal?.aborted).toBe(true);
  fireEvent.keyDown(input, { key: "Escape" });
  expect(fetcher.mock.calls[1][1]?.signal?.aborted).toBe(true);
  expect(screen.queryByRole("listbox")).toBeNull();
});

it("shows a slow lookup, times out, retries the same query and supports keyboard selection", async () => {
  const fetcher = vi.fn<typeof fetch>().mockImplementationOnce(pendingSearch).mockResolvedValueOnce(Response.json(result));
  vi.stubGlobal("fetch", fetcher);
  const onChange = vi.fn();
  render(<StockPicker selected={[]} onChange={onChange} />);
  const input = screen.getByRole<HTMLInputElement>("combobox");
  fireEvent.change(input, { target: { value: "茅台" } });
  await act(() => vi.advanceTimersByTimeAsync(4000));
  expect(screen.getByRole("status").textContent).toContain("响应较慢");
  await act(() => vi.advanceTimersByTimeAsync(22000));
  expect(screen.getByRole("status").textContent).toContain("超时");
  expect(input.value).toBe("茅台");
  expect(onChange).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "重试" }));
  await act(() => vi.advanceTimersByTimeAsync(250));
  expect(document.activeElement).toBe(input);
  expect(fetcher.mock.calls[1][0]).toEqual(fetcher.mock.calls[0][0]);
  fireEvent.keyDown(input, { key: "Enter" });
  expect(onChange).toHaveBeenCalledWith([stock]);
});
