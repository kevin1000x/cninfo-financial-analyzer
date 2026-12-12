// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ServiceNotice } from "./ServiceNotice";

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers(); });
const tick = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

it("shows slow service feedback and stops as soon as readiness is confirmed", async () => {
  const fetcher = vi.fn().mockRejectedValueOnce(new TypeError("network"))
    .mockResolvedValueOnce(new Response(null, { status: 503 }))
    .mockResolvedValueOnce(Response.json({ ready: true }));
  vi.stubGlobal("fetch", fetcher);
  render(<ServiceNotice />);
  await tick(3001);
  expect(screen.getByText(/正在连接分析服务/)).toBeTruthy();
  await tick(100000);
  expect(fetcher).toHaveBeenCalledTimes(3);
  expect(screen.queryByRole("status")).toBeNull();
});

it("stops after three attempts, lets a user check again and cancels on unmount", async () => {
  const fetcher = vi.fn().mockRejectedValue(new TypeError("network"));
  vi.stubGlobal("fetch", fetcher);
  const page = render(<ServiceNotice />);
  await tick(60000);
  expect(fetcher).toHaveBeenCalledTimes(3);
  fireEvent.click(screen.getByRole("button", { name: "重新检查" }));
  await tick(150);
  page.unmount();
  await tick(60000);
  expect(fetcher).toHaveBeenCalledTimes(4);
  expect(fetcher.mock.calls[3][1].signal.aborted).toBe(true);
});
