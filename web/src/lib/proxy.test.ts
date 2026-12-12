import { afterEach, expect, it, vi } from "vitest";
import { onRequest } from "../../functions/api/proxy/[[path]]";
afterEach(() => vi.unstubAllGlobals());
const base = { API_BASE: "https://backend.example", AUTH_MODE: "supabase" as const };

it("never lends the legacy token to arbitrary upstream routes", async () => {
  const fetcher = vi.fn(); vi.stubGlobal("fetch", fetcher);
  const response = await onRequest({ request: new Request("https://web.example/api/proxy/audit/verify"), env: { ...base, AUTH_MODE: "legacy", API_TOKEN: "service-secret" }, params: { path: ["audit", "verify"] } });
  expect(response.status).toBe(404); expect(fetcher).not.toHaveBeenCalled();
});
it("rejects anonymous job requests in Supabase mode", async () => {
  const fetcher = vi.fn(); vi.stubGlobal("fetch", fetcher);
  const response = await onRequest({ request: new Request("https://web.example/api/proxy/jobs", { method: "POST" }), env: base, params: { path: ["jobs"] } });
  expect(response.status).toBe(401); expect(fetcher).not.toHaveBeenCalled();
});
it("forwards user Bearer and resume id without cookies or internal token headers", async () => {
  const fetcher = vi.fn<typeof fetch>(async () => new Response("data: {}\n\n", { headers: { "Content-Type": "text/event-stream" } })); vi.stubGlobal("fetch", fetcher);
  const response = await onRequest({ request: new Request("https://web.example/api/proxy/jobs/abc/stream", { headers: { Authorization: "Bearer user-session", Cookie: "secret", "X-Finaudit-Token": "spoof", "Last-Event-ID": "4" } }), env: base, params: { path: ["jobs", "abc", "stream"] } });
  expect(response.status).toBe(200);
  const [, init] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
  const headers = new Headers(init.headers);
  expect(headers.get("Authorization")).toBe("Bearer user-session"); expect(headers.get("Last-Event-ID")).toBe("4"); expect(headers.has("cookie")).toBe(false); expect(headers.has("x-finaudit-token")).toBe(false);
  expect(await response.text()).toBe("data: {}\n\n");
});
it("keeps the stock directory public and enforces exact methods", async () => {
  vi.stubGlobal("fetch", vi.fn<typeof fetch>(async () => Response.json({ items: [] })));
  expect((await onRequest({ request: new Request("https://web.example/api/proxy/stocks"), env: base, params: { path: ["stocks"] } })).status).toBe(200);
  expect((await onRequest({ request: new Request("https://web.example/api/proxy/jobs/abc/cancel"), env: base, params: { path: ["jobs", "abc", "cancel"] } })).status).toBe(405);
});

it("requires user authentication for history and watchlists", async () => {
  const fetcher = vi.fn(); vi.stubGlobal("fetch", fetcher);
  for (const path of ["me/jobs", "me/watchlist", "me/watchlist/600519"]) {
    const method = path.endsWith("600519") ? "PUT" : "GET";
    const response = await onRequest({ request: new Request(`https://web.example/api/proxy/${path}`, { method }), env: base, params: { path: path.split("/") } });
    expect(response.status).toBe(401);
  }
  expect(fetcher).not.toHaveBeenCalled();
});

it("forwards only allowed personal routes and preserves pagination and the user token", async () => {
  const fetcher = vi.fn<typeof fetch>(async () => Response.json({ items: [] })); vi.stubGlobal("fetch", fetcher);
  for (const [path, method] of [["me/jobs", "GET"], ["me/watchlist", "GET"], ["me/watchlist/600519", "PUT"], ["me/watchlist/600519", "DELETE"]]) {
    const response = await onRequest({ request: new Request(`https://web.example/api/proxy/${path}?limit=20&offset=20`, { method, headers: { Authorization: "Bearer account-a" } }), env: base, params: { path: path.split("/") } });
    expect(response.status).toBe(200);
    const [url, init] = fetcher.mock.calls.at(-1)!;
    expect(url).toBe(`https://backend.example/${path}?limit=20&offset=20`);
    expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer account-a");
  }
  const rejected = await onRequest({ request: new Request("https://web.example/api/proxy/me/watchlist/600519", { method: "POST", headers: { Authorization: "Bearer account-a" } }), env: base, params: { path: ["me", "watchlist", "600519"] } });
  expect(rejected.status).toBe(405);
});

it("requires a user token for rerun and deletion, then preserves that token and the empty deletion response", async () => {
  const fetcher = vi.fn<typeof fetch>(async (_url, init) => init?.method === "DELETE" ? new Response(null, { status: 204 }) : Response.json({ job_id: "new-id", status: "pending" }));
  vi.stubGlobal("fetch", fetcher);
  for (const [path, method] of [["jobs/old-id/rerun", "POST"], ["jobs/old-id", "DELETE"]]) {
    const url = `https://web.example/api/proxy/${path}`;
    expect((await onRequest({ request: new Request(url, { method }), env: base, params: { path: path.split("/") } })).status).toBe(401);
    const response = await onRequest({ request: new Request(url, { method, headers: { Authorization: "Bearer account-a", Cookie: "private", "X-Finaudit-Token": "spoof" } }), env: base, params: { path: path.split("/") } });
    expect(response.status).toBe(method === "DELETE" ? 204 : 200);
    const [upstream, init] = fetcher.mock.calls.at(-1)!;
    expect(upstream).toBe(`https://backend.example/${path}`);
    expect(init?.method).toBe(method);
    const headers = new Headers(init?.headers);
    expect(headers.get("Authorization")).toBe("Bearer account-a");
    expect(headers.has("Cookie")).toBe(false); expect(headers.has("X-Finaudit-Token")).toBe(false);
    if (method === "DELETE") expect(await response.text()).toBe("");
  }
  expect(fetcher).toHaveBeenCalledTimes(2);
});

it("does not widen deletion or rerun permissions to adjacent paths or methods", async () => {
  const fetcher = vi.fn(); vi.stubGlobal("fetch", fetcher);
  for (const [path, method, status] of [["jobs/id/rerun", "GET", 405], ["jobs/id/rerun", "DELETE", 405], ["jobs/id", "POST", 405], ["jobs/id/result", "DELETE", 405], ["jobs/id/stream", "DELETE", 405], ["jobs/id/rerun/extra", "POST", 404], ["jobs/../me", "DELETE", 404]] as const) {
    const response = await onRequest({ request: new Request(`https://web.example/api/proxy/${path}`, { method, headers: { Authorization: "Bearer account-a" } }), env: base, params: { path: path.split("/") } });
    expect(response.status).toBe(status);
  }
  expect(fetcher).not.toHaveBeenCalled();
});

import { onRequest as auditProxy } from "../../functions/api/audit/[[path]]";
it("audit keeps service token separate while forwarding user authentication", async () => {
  const fetcher = vi.fn<typeof fetch>(async () => Response.json({})); vi.stubGlobal("fetch", fetcher);
  const response = await auditProxy({ request: new Request("https://web.example/api/audit/verify", { method: "POST", headers: { Authorization: "Bearer user-session", "X-Finaudit-Token": "spoofed" }, body: '{"text":"test"}' }), env: { AUTH_MODE: "supabase", AUDIT_API_BASE: "https://backend.example/audit", AUDIT_API_TOKEN: "service-secret" }, params: { path: ["verify"] } });
  expect(response.status).toBe(200);
  const [, init] = fetcher.mock.calls[0]!;
  const headers = new Headers(init?.headers);
  expect(headers.get("Authorization")).toBe("Bearer user-session"); expect(headers.get("X-Finaudit-Token")).toBe("service-secret");
});
it("audit denies anonymous and platform-token replacement in Supabase mode", async () => {
  const fetcher = vi.fn(); vi.stubGlobal("fetch", fetcher);
  const context = { request: new Request("https://web.example/api/audit/coverage"), env: { AUTH_MODE: "supabase" as const, AUDIT_API_BASE: "https://backend.example/audit", AUDIT_API_TOKEN: "service-secret" }, params: { path: ["coverage"] } };
  expect((await auditProxy(context)).status).toBe(401);
  expect((await auditProxy({ ...context, env: { ...context.env, AUDIT_PLATFORM_TOKEN: "platform" } })).status).toBe(500);
  expect(fetcher).not.toHaveBeenCalled();
});

it("exposes only the readiness boolean without forwarding credentials, query or internal checks", async () => {
  const fetcher = vi.fn<typeof fetch>()
    .mockResolvedValueOnce(Response.json({ ready: true, checks: { private: true } }))
    .mockResolvedValueOnce(Response.json({ ready: false }))
    .mockResolvedValueOnce(new Response("<html>starting</html>"))
    .mockRejectedValueOnce(new TypeError("network"));
  vi.stubGlobal("fetch", fetcher);
  const context = {
    request: new Request("https://web.example/api/proxy/readyz?extra=test", { headers: { Authorization: "Bearer private" } }),
    env: { ...base, AUTH_MODE: "legacy" as const, API_TOKEN: "legacy" },
    params: { path: ["readyz"] },
  };
  for (const expected of [true, false, false, false]) {
    const response = await onRequest(context);
    expect(response.status).toBe(expected ? 200 : 503);
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(await response.json()).toEqual({ ready: expected });
  }
  expect(fetcher.mock.calls[0][0]).toBe("https://backend.example/readyz");
  expect(fetcher.mock.calls[0][1]?.headers).toBeUndefined();
  const post = new Request("https://web.example/api/proxy/readyz", { method: "POST" });
  expect((await onRequest({ ...context, request: post })).status).toBe(405);
  expect(fetcher).toHaveBeenCalledTimes(4);
});
