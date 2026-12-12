// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { cancelJob, createJob, downloadResult, getJob, rerunJob, streamJob } from "@/lib/api";
import type { JobSnapshot } from "@/lib/types";
import { StreamView } from "./StreamView";

vi.mock("@/lib/api", () => ({
  getJob: vi.fn(), streamJob: vi.fn(), downloadResult: vi.fn(),
  createJob: vi.fn(), rerunJob: vi.fn(), cancelJob: vi.fn(),
}));

const job: JobSnapshot = {
  id: "job-a", status: "running", started_at: null, finished_at: null,
  error: null, result_path: null, history_length: 0,
  spec: { company_codes: ["600519"], years: [2023], report_types: ["annual"] },
};
const done: JobSnapshot = {
  ...job, status: "done", download_available: true, artifact_status: "stored", artifact_durable: true,
};
const recovery = () => screen.findByRole("button", { name: "恢复任务进度" });
const reset = () => screen.getByRole("button", { name: "新分析" });
const props = { snapshot: job, preview: [], stocks: [], onTerminal: vi.fn(), onReset: vi.fn() };

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(streamJob).mockRejectedValue(new Error("重试耗尽"));
});
afterEach(() => {
  cleanup();
  expect(createJob).not.toHaveBeenCalled();
  expect(rerunJob).not.toHaveBeenCalled();
  expect(cancelJob).not.toHaveBeenCalled();
});

it("recovers the original completed job once, unlocks new analysis and uses its attachment", async () => {
  let finish!: (snapshot: JobSnapshot) => void;
  vi.mocked(getJob).mockReturnValue(new Promise(resolve => { finish = resolve; }));
  render(<StreamView {...props} />);
  const button = await recovery();
  expect(reset().hasAttribute("disabled")).toBe(true);
  expect(getJob).not.toHaveBeenCalled();
  fireEvent.click(button);
  fireEvent.click(button);
  expect(getJob).toHaveBeenCalledExactlyOnceWith(job.id, expect.any(AbortSignal));
  await act(async () => finish(done));
  expect(props.onTerminal).toHaveBeenCalledOnce();
  expect(reset().hasAttribute("disabled")).toBe(false);
  expect(streamJob).toHaveBeenCalledOnce();
  expect(screen.queryByRole("alert")).toBeNull();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "下载 xlsx" })); });
  expect(downloadResult).toHaveBeenCalledExactlyOnceWith(job.id);
  fireEvent.click(reset());
  expect(props.onReset).toHaveBeenCalledOnce();
});

it("recovers from early EOF, rejects old callbacks and deduplicates the log after reconnection", async () => {
  const log = { id: "1", event: "log", data: JSON.stringify({ type: "log", message: "读取原文", ts: "2026-01-01" }) };
  vi.mocked(streamJob)
    .mockImplementationOnce(async (_id, _signal, receive, connection) => {
      receive(log);
      connection("正在自动恢复");
      receive({ id: "2", event: "eof", data: '{"type":"eof"}' });
    })
    .mockImplementationOnce(async (_id, signal, receive) => {
      receive(log);
      await new Promise<void>(resolve => signal.addEventListener("abort", () => resolve(), { once: true }));
    });
  vi.mocked(getJob)
    .mockResolvedValueOnce({ ...job, progress: { total: 2, done: 1, succeeded: 1, failed: 0, items: [] } })
    .mockResolvedValueOnce(done);
  render(<StreamView {...props} />);
  fireEvent.click(await recovery());
  await waitFor(() => expect(streamJob).toHaveBeenCalledTimes(2));
  expect(screen.queryByText("正在自动恢复")).toBeNull();
  expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("1");
  const [first, second] = vi.mocked(streamJob).mock.calls;
  expect(first[1].aborted).toBe(true);
  expect(second[0]).toBe(job.id);
  act(() => {
    first[2]({ id: "99", event: "error", data: '{"type":"error","error":"已过时"}' });
    first[3]("过期连接");
  });
  expect(screen.queryByText("过期连接")).toBeNull();
  expect(props.onTerminal).not.toHaveBeenCalled();
  expect(screen.getAllByText("读取原文")).toHaveLength(1);
  await act(async () => {
    second[2]({ id: "3", event: "done", data: '{"type":"done","rows":1}' });
  });
  expect(props.onTerminal).toHaveBeenCalledOnce();
  expect(await screen.findByRole("button", { name: "下载 xlsx" })).toBeTruthy();
});

it("keeps recovery available on read errors and cannot apply another job's snapshot", async () => {
  vi.mocked(getJob)
    .mockRejectedValueOnce(new Error("服务暂不可用"))
    .mockResolvedValueOnce({ ...done, id: "other" })
    .mockResolvedValueOnce({ ...job, status: "cancelled" });
  render(<StreamView {...props} />);
  fireEvent.click(await recovery());
  await screen.findByText("服务暂不可用");
  fireEvent.click(await recovery());
  await screen.findByText("无法确认原任务的状态，请重试。");
  expect(props.onTerminal).not.toHaveBeenCalled();
  expect(reset().hasAttribute("disabled")).toBe(true);
  fireEvent.click(await recovery());
  await screen.findByText("已取消");
  expect(reset().hasAttribute("disabled")).toBe(false);
  expect(props.onTerminal).toHaveBeenCalledOnce();
  expect(streamJob).toHaveBeenCalledOnce();
});

it("aborts a recovery read on unmount and ignores late completion", async () => {
  let finish!: (snapshot: JobSnapshot) => void;
  vi.mocked(getJob).mockReturnValue(new Promise(resolve => { finish = resolve; }));
  const view = render(<StreamView {...props} />);
  fireEvent.click(await recovery());
  view.unmount();
  expect(vi.mocked(getJob).mock.calls[0][1]?.aborted).toBe(true);
  await act(async () => finish(done));
  expect(props.onTerminal).not.toHaveBeenCalled();
  expect(streamJob).toHaveBeenCalledOnce();
});

it("does not offer recovery if a terminal event preceded a failed stream", async () => {
  vi.mocked(getJob).mockResolvedValueOnce(done);
  vi.mocked(streamJob).mockImplementationOnce(async (_id, _signal, receive) => {
    receive({ id: "1", event: "done", data: '{"type":"done","rows":1}' });
    throw new Error("连接中断");
  });
  render(<StreamView {...props} />);
  await screen.findByRole("button", { name: "下载 xlsx" });
  expect(screen.queryByRole("button", { name: "恢复任务进度" })).toBeNull();
  expect(props.onTerminal).toHaveBeenCalledOnce();
});
