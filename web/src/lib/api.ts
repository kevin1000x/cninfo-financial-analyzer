import { authenticatedFetch } from "./auth";
import { readSse, type StreamEvent } from "./sse";
import type {
  CreateJobRequest,
  CreateJobResponse,
  JobSnapshot,
  JobSummary,
} from "./types";
import type { Stock } from "./stocks";

const BASE = "/api/proxy";

async function asJson<T>(resp: Response): Promise<T> {
  if (!resp.ok) {
    let detail: unknown = await resp.text().catch(() => "");
    try {
      detail = JSON.parse(detail as string);
    } catch {
      // leave as text
    }
    throw new ApiError(resp.status, detail);
  }
  return (await resp.json()) as T;
}

export class ApiError extends Error {
  public readonly status: number;
  public readonly detail: unknown;
  constructor(status: number, detail: unknown) {
    super(apiErrorMessage(status, detail));
    this.status = status;
    this.detail = detail;
  }
}

const API_ERROR_MESSAGES: Record<number, string> = {
  401: "登录已失效，请重新登录。",
  403: "当前账户没有权限进行此操作。",
  404: "未找到这条记录，请刷新后重试。",
  409: "任务状态已变化，请刷新后重试。",
  410: "结果文件已过期或不可用，请重新运行分析。",
  422: "提交内容有误，请检查公司代码、报告期与分析选项。",
  429: "分析服务正忙，请稍后重试。",
  503: "服务暂不可用，请稍后重试。",
};

function apiErrorMessage(status: number, detail: unknown): string {
  // Transport callers may pass a parsed FastAPI response or its raw JSON text.
  // Preserve a concise Chinese detail, never stringify internal error fields.
  let candidate = detail;
  for (let depth = 0; depth < 3; depth++) {
    if (typeof candidate === "string") {
      const value = candidate.trim();
      if (value.startsWith("{") || value.startsWith("[") || value.startsWith('"')) {
        try { candidate = JSON.parse(value); continue; }
        catch { break; }
      }
      if (/[\u3400-\u9fff]/.test(value) && value.length <= 240 && !["{", "}", "[", "]", "<", ">"].some(character => value.includes(character))) return value;
      break;
    }
    if (candidate && typeof candidate === "object" && !Array.isArray(candidate) && "detail" in candidate) {
      candidate = candidate.detail;
      continue;
    }
    break;
  }
  return API_ERROR_MESSAGES[status] ?? (status >= 500 ? "服务暂时出错，请稍后重试。" : "请求未完成，请稍后重试。");
}

// A lost acknowledgement can mean a real job exists. Never resend a POST.
async function startJob(url: string, init: RequestInit): Promise<CreateJobResponse> {
  const signal = AbortSignal.timeout(45_000);
  try {
    const response = await authenticatedFetch(url, { ...init, method: "POST", signal });
    const job = await asJson<CreateJobResponse>(response);
    if (!job?.job_id || !job.status) throw new TypeError("Missing job acknowledgement");
    return job;
  } catch (error) {
    if (signal.aborted || error instanceof TypeError || error instanceof SyntaxError ||
        (error instanceof ApiError && error.status >= 500)) {
      throw new Error("未能确认任务是否创建。请先到“我的记录”刷新查看，避免重复提交。", { cause: error });
    }
    throw error;
  }
}

export function createJob(req: CreateJobRequest): Promise<CreateJobResponse> {
  return startJob(`${BASE}/jobs`, {
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(req),
  });
}

// A stalled lookup must not leave the editor or the history toolbar locked.
async function readJobData<T>(url: string, signal?: AbortSignal) {
  const deadline = AbortSignal.timeout(35_000);
  try {
    return await asJson<T>(await authenticatedFetch(url, {
      signal: signal ? AbortSignal.any([signal, deadline]) : deadline,
    }));
  } catch (error) {
    if (signal?.aborted) throw error;
    if (deadline.aborted || error instanceof TypeError || error instanceof SyntaxError) {
      throw new Error("暂时无法读取任务状态，请稍后刷新或重试。", { cause: error });
    }
    throw error;
  }
}

export async function getJob(jobId: string, signal?: AbortSignal): Promise<JobSnapshot> {
  return readJobData<JobSnapshot>(`${BASE}/jobs/${encodeURIComponent(jobId)}`, signal);
}

export async function rerunJob(jobId: string): Promise<CreateJobResponse> {
  return startJob(`${BASE}/jobs/${encodeURIComponent(jobId)}/rerun`, {});
}

export async function deleteJob(jobId: string): Promise<void> {
  const response = await authenticatedFetch(`${BASE}/jobs/${encodeURIComponent(jobId)}`, { method: "DELETE" });
  if (!response.ok) throw new ApiError(response.status, await response.text());
}

export async function listJobs(offset = 0, signal?: AbortSignal): Promise<{ items: JobSummary[]; total: number }> {
  return readJobData<{ items: JobSummary[]; total: number }>(`${BASE}/me/jobs?limit=20&offset=${offset}`, signal);
}

export async function getWatchlist(signal?: AbortSignal): Promise<{ items: Stock[] }> {
  return asJson(await authenticatedFetch(`${BASE}/me/watchlist`, { signal }));
}

export async function saveWatchlistStock(code: string): Promise<void> {
  const response = await authenticatedFetch(`${BASE}/me/watchlist/${encodeURIComponent(code)}`, { method: "PUT" });
  if (!response.ok) throw new ApiError(response.status, await response.text());
}

export async function removeWatchlistStock(code: string): Promise<void> {
  const response = await authenticatedFetch(`${BASE}/me/watchlist/${encodeURIComponent(code)}`, { method: "DELETE" });
  if (!response.ok) throw new ApiError(response.status, await response.text());
}

export function streamUrl(jobId: string): string {
  return `${BASE}/jobs/${jobId}/stream`;
}

/**
 * Ask the backend to terminate a running job and free the single job slot.
 * Answers 202 — the runner only flags the job, and the pump thread publishes
 * the terminal `cancelled` status over SSE once the worker process is dead.
 */
export async function cancelJob(
  jobId: string,
): Promise<{ job_id: string; cancel_requested: boolean }> {
  const resp = await authenticatedFetch(`${BASE}/jobs/${jobId}/cancel`, { method: "POST" });
  return asJson<{ job_id: string; cancel_requested: boolean }>(resp);
}

export function resultUrl(jobId: string): string {
  return `${BASE}/jobs/${jobId}/result`;
}

export async function downloadResult(jobId: string): Promise<void> {
  const resp = await authenticatedFetch(resultUrl(jobId));
  if (!resp.ok) {
    throw new ApiError(resp.status, await resp.text().catch(() => ""));
  }
  const blob = await resp.blob();
  const filename =
    parseFilename(resp.headers.get("Content-Disposition")) ??
    `master_summary_${jobId.slice(0, 8)}.xlsx`;
  triggerDownload(blob, filename);
}

function parseFilename(disposition: string | null): string | null {
  if (!disposition) return null;
  const m = disposition.match(/filename\*?=(?:UTF-8'')?["']?([^"';]+)["']?/i);
  return m ? decodeURIComponent(m[1]) : null;
}

function triggerDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}


export async function streamJob(jobId: string, signal: AbortSignal, onEvent: (event: StreamEvent) => boolean | void, onConnection: (message: string | null) => void): Promise<void> {
  let lastId = "";
  for (let attempt = 0; !signal.aborted; attempt++) {
    let ended = false;
    try {
      const response = await authenticatedFetch(streamUrl(jobId), {
        signal,
        headers: { Accept: "text/event-stream", ...(lastId ? { "Last-Event-ID": lastId } : {}) },
      });
      if (!response.ok) throw new ApiError(response.status, await response.text());
      if (!response.headers.get("content-type")?.includes("text/event-stream")) throw new Error("服务返回了无效的事件流。");
      onConnection(null);
      await readSse(response, event => {
        if (event.id) lastId = event.id;
        const result = onEvent(event);
        if (event.event === "eof" || result === false) { ended = true; return false; }
      }, signal);
      if (ended || signal.aborted) return;
    } catch (error) {
      if (signal.aborted) return;
      if (error instanceof ApiError && error.status >= 400 && error.status < 500) throw error;
      if (attempt >= 4) throw error;
    }
    if (attempt >= 4) throw new Error("事件流多次中断，请刷新页面恢复任务。");
    onConnection("连接中断，正在恢复任务进度…");
    await new Promise<void>(resolve => {
      const done = () => { clearTimeout(timer); signal.removeEventListener("abort", done); resolve(); };
      const timer = setTimeout(done, Math.min(1000 * 2 ** attempt, 8000));
      signal.addEventListener("abort", done, { once: true });
    });
  }
}
