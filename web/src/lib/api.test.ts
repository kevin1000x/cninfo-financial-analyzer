import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, cancelJob, createJob, deleteJob, rerunJob } from "./api";


// Transport contract tests use an explicit auth boundary; real local .env files
// must not decide whether these mocked HTTP requests are allowed. auth.test.ts
// separately exercises configured, signed-out and token-bearing sessions.
vi.mock("./auth", () => ({
  authenticatedFetch: (input: RequestInfo | URL, init?: RequestInit) =>
    fetch(input, { ...init, headers: new Headers(init?.headers) }),
}));

function jsonResponse(body: unknown, status: number): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("cancelJob", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("POSTs to the cancel route and returns the acknowledgement", async () => {
    const fetchMock = vi.fn(
      async () => jsonResponse({ job_id: "abc", cancel_requested: true }, 202),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(cancelJob("abc123")).resolves.toEqual({
      job_id: "abc",
      cancel_requested: true,
    });
    expect(fetchMock).toHaveBeenCalledWith("/api/proxy/jobs/abc123/cancel", {
      method: "POST",
      headers: expect.any(Headers),
    });
  });

  it("surfaces a 409 refusal as an ApiError carrying the status", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse({ detail: "job already finished: status=done" }, 409),
      ),
    );

    const err = await cancelJob("abc123").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toHaveProperty("status", 409);
    expect(err).toHaveProperty("detail", {
      detail: "job already finished: status=done",
    });
  });
});

describe("API error messages", () => {
  it.each([
    [401, "登录已失效，请重新登录。"],
    [403, "当前账户没有权限进行此操作。"],
    [404, "未找到这条记录，请刷新后重试。"],
    [410, "结果文件已过期或不可用，请重新运行分析。"],
    [422, "提交内容有误，请检查公司代码、报告期与分析选项。"],
    [429, "分析服务正忙，请稍后重试。"],
    [503, "服务暂不可用，请稍后重试。"],
  ])("maps status %s without exposing internal JSON", (status, message) => {
    const detail = { detail: "upstream internal failure", running_id: "private-job-id" };
    const error = new ApiError(status, detail);
    expect(error.message).toBe(message);
    expect(error.status).toBe(status);
    expect(error.detail).toBe(detail);
  });
  it("keeps a Chinese server detail from parsed or raw JSON", () => {
    const detail = { detail: "当前批次正在处理，请稍后重试。", running_id: "private-job-id" };
    expect(new ApiError(429, detail).message).toBe(detail.detail);
    expect(new ApiError(429, JSON.stringify(detail)).message).toBe(detail.detail);
  });
  it("does not expose validation internals, malformed JSON, or HTML responses", () => {
    expect(new ApiError(422, { detail: [{ loc: ["body", "years"], msg: "年份无效", input: "private-input" }] }).message).toBe("提交内容有误，请检查公司代码、报告期与分析选项。");
    expect(new ApiError(503, '{"detail":"服务错误",broken').message).toBe("服务暂不可用，请稍后重试。");
    expect(new ApiError(502, "<html>内部服务错误</html>").message).toBe("服务暂时出错，请稍后重试。");
  });
});

describe("history mutations", () => {
  afterEach(() => vi.unstubAllGlobals());
  it("reruns the saved server configuration without submitting a replacement body", async () => {
    const fetcher = vi.fn(async () => jsonResponse({ job_id: "new-id", status: "pending" }, 200));
    vi.stubGlobal("fetch", fetcher);
    await expect(rerunJob("old-id")).resolves.toEqual({ job_id: "new-id", status: "pending" });
    expect(fetcher).toHaveBeenCalledWith("/api/proxy/jobs/old-id/rerun", { method: "POST", headers: expect.any(Headers), signal: expect.any(AbortSignal) });
  });
  it("accepts an empty 204 deletion response without trying to parse JSON", async () => {
    const fetcher = vi.fn(async () => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetcher);
    await expect(deleteJob("old-id")).resolves.toBeUndefined();
    expect(fetcher).toHaveBeenCalledWith("/api/proxy/jobs/old-id", { method: "DELETE", headers: expect.any(Headers) });
  });
  it("preserves refusal statuses so callers can distinguish a missing record from cleanup failure", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({ detail: "not found" }, 404)));
    await expect(deleteJob("old-id")).rejects.toMatchObject({ status: 404 });
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({ detail: "busy" }, 429)));
    await expect(rerunJob("old-id")).rejects.toMatchObject({ status: 429 });
  });
});

describe("uncertain job creation", () => {
  afterEach(() => vi.unstubAllGlobals());
  it.each(["dropped", "gateway", "invalid"] as const)("does not replay a %s response", async failure => {
    const fetcher = vi.fn(async () => {
      if (failure === "dropped") throw new TypeError("network");
      if (failure === "gateway") return new Response(null, { status: 504 });
      return Response.json({});
    });
    vi.stubGlobal("fetch", fetcher);
    await expect(createJob({ company_codes: ["600519"], years: [2023], report_types: ["annual"] }))
      .rejects.toThrow("我的记录");
    expect(fetcher).toHaveBeenCalledTimes(1);
    await expect(rerunJob("saved-id")).rejects.toThrow("避免重复提交");
    expect(fetcher).toHaveBeenCalledTimes(2);
  });
});
