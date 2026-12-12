// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Session } from "@supabase/supabase-js";
import App from "@/App";
import { AuthContext } from "@/lib/authContext";
import { AuthDialog } from "./AuthPanel";
import { WatchlistPanel } from "./WatchlistPanel";
import { HistoryView } from "./HistoryView";
import { StreamView } from "./StreamView";
import { TaskConfiguration } from "./TaskConfiguration";
import type { JobSnapshot, JobSummary } from "@/lib/types";
import type { StreamEvent } from "@/lib/sse";
import { ApiError } from "@/lib/api";
import { loadActiveJobId, saveActiveJobId } from "@/lib/jobStore";

const mocks = vi.hoisted(() => ({ getWatchlist: vi.fn(), saveWatchlistStock: vi.fn(), removeWatchlistStock: vi.fn(), listJobs: vi.fn(), getJob: vi.fn(), createJob: vi.fn(), rerunJob: vi.fn(), deleteJob: vi.fn(), streamJob: vi.fn(), cancelJob: vi.fn(), downloadResult: vi.fn(), signIn: vi.fn(), signUp: vi.fn(), resetPassword: vi.fn(), updateUser: vi.fn(), signOut: vi.fn(), searchStocks: vi.fn() }));
vi.mock("@/lib/api", async importOriginal => ({ ...await importOriginal<object>(), ...mocks }));
vi.mock("@/lib/auth", () => ({ authRequired: true, AUTH_REDIRECT_URL: "https://app.rgt7611lab.dpdns.org/", supabase: { auth: { signInWithPassword: mocks.signIn, signUp: mocks.signUp, resetPasswordForEmail: mocks.resetPassword, updateUser: mocks.updateUser, signOut: mocks.signOut } }, authenticatedFetch: vi.fn() }));
vi.mock("@/lib/stocks", async importOriginal => ({ ...await importOriginal<object>(), searchStocks: mocks.searchStocks }));
const stock = { code: "600519", name: "贵州茅台", market: "SH", supported: true };
const session = { user: { id: "user-a", email: "research@example.com" } } as Session;
function provider(children: React.ReactNode, loggedIn = false) { return <AuthContext.Provider value={{ session: loggedIn ? session : null, ready: true, error: null, recovering: false, finishRecovery() {} }}>{children}</AuthContext.Provider>; }
const completed: JobSummary = { id: "saved-job", status: "done", created_at: "2026-12-01T12:00:00Z", updated_at: "2026-12-01T12:10:00Z", started_at: null, finished_at: null, error: null, result_path: "result.xlsx", history_length: 0, spec: { company_codes: ["600519"], years: [2023], report_types: ["annual"] }, progress: { done: 1, total: 1, succeeded: 1, failed: 0, items: [{ code: "600519", year: 2023, report_type: "annual", status: "done", stage: "completed" }] }, rows: 1, download_available: false };
beforeEach(() => {
  vi.resetAllMocks(); localStorage.clear(); window.location.hash = "";
  mocks.getWatchlist.mockResolvedValue({ items: [] }); mocks.listJobs.mockResolvedValue({ items: [], total: 0 });
  mocks.searchStocks.mockResolvedValue({ items: [stock], total: 1, updated_at: null, stale: false });
  mocks.streamJob.mockImplementation(async () => {});
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", { configurable: true, value() { this.open = true; } });
  Object.defineProperty(HTMLDialogElement.prototype, "close", { configurable: true, value() { this.open = false; } });
});
afterEach(() => cleanup());

it("lets anonymous researchers configure a batch and opens an account dialog instead of submitting", async () => {
  const user = userEvent.setup();
  render(provider(<App />));
  await user.type(screen.getByRole("combobox"), "茅台");
  await user.click(await screen.findByRole("button", { name: /600519.*贵州茅台.*SH/ }));
  expect(screen.getByText("配置预览 · 尚未提交")).toBeTruthy();
  await user.click(screen.getByRole("button", { name: /开始分析/ }));
  expect(screen.getByRole("dialog", { name: "登录工作台" })).toBeTruthy();
  expect(mocks.createJob).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "关闭账户弹窗" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.getByRole("button", { name: "移除 贵州茅台" })).toBeTruthy();
});

it("keeps the selected research configuration when the identity changes", async () => {
  const user = userEvent.setup();
  const view = render(provider(<App />));
  await user.type(screen.getByRole("combobox"), "茅台");
  await user.click(await screen.findByRole("button", { name: /600519.*贵州茅台.*SH/ }));
  view.rerender(provider(<App />, true));
  expect(screen.getByRole("button", { name: "移除 贵州茅台" })).toBeTruthy();
  expect(await screen.findByText("还没有自选。选好公司后，点击右上方收藏。")).toBeTruthy();
});

it("saves canonical company codes, selects a saved company and removes it from the account", async () => {
  const user = userEvent.setup(); const onSelect = vi.fn();
  mocks.getWatchlist.mockResolvedValueOnce({ items: [] }).mockResolvedValueOnce({ items: [stock] }).mockResolvedValueOnce({ items: [] });
  mocks.saveWatchlistStock.mockResolvedValue(undefined); mocks.removeWatchlistStock.mockResolvedValue(undefined);
  render(provider(<WatchlistPanel selected={[stock]} onSelect={onSelect} onAuthRequest={vi.fn()} />, true));
  await screen.findByText("还没有自选。选好公司后，点击右上方收藏。");
  await user.click(screen.getByRole("button", { name: "收藏已选公司" }));
  const select = await screen.findByRole("button", { name: /贵州茅台.*600519/ });
  expect(mocks.saveWatchlistStock).toHaveBeenCalledWith("600519");
  await user.click(select); expect(onSelect).toHaveBeenCalledWith(stock);
  await user.click(screen.getByRole("button", { name: "从自选移除 贵州茅台" }));
  await waitFor(() => expect(mocks.removeWatchlistStock).toHaveBeenCalledWith("600519"));
  await screen.findByText("还没有自选。选好公司后，点击右上方收藏。");
});

it("shows persisted history without offering unavailable attachments and opens its real snapshot", async () => {
  const user = userEvent.setup(); const onOpen = vi.fn().mockResolvedValue(undefined);
  mocks.listJobs.mockResolvedValue({ items: [completed], total: 1 });
  render(<HistoryView onOpen={onOpen} onRerun={vi.fn()} onDeleted={vi.fn()} />);
  await screen.findByText("附件不可用");
  expect(screen.queryByRole("button", { name: "下载" })).toBeNull();
  await user.click(screen.getByRole("button", { name: "查看" }));
  expect(onOpen).toHaveBeenCalledWith(completed);
});

it("does not reopen SSE for a terminal historical job", () => {
  render(<StreamView snapshot={completed} preview={[]} stocks={[stock]} onTerminal={vi.fn()} onReset={vi.fn()} />);
  expect(mocks.streamJob).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "附件不可用" }).hasAttribute("disabled")).toBe(true);
  expect(screen.getByText("这是已保存的任务记录")).toBeTruthy();
});

it("renders server progress, distinguishes skipped reports, and warns when cloud history was not saved", async () => {
  let receive: ((event: StreamEvent) => boolean | void) | undefined;
  mocks.streamJob.mockImplementation(async (_id, _signal, onEvent) => { receive = onEvent; });
  const running: JobSnapshot = { ...completed, status: "running", history_saved: true, progress: { ...completed.progress, done: 0, succeeded: 0, items: [{ ...completed.progress.items[0], status: "pending", stage: "pending" }] } };
  render(<StreamView snapshot={running} preview={[]} stocks={[stock]} onTerminal={vi.fn()} onReset={vi.fn()} />);
  act(() => { receive?.({ id: "1", event: "task_progress", data: JSON.stringify({ type: "task_progress", history_saved: false, progress: { done: 1, total: 1, succeeded: 0, failed: 0, items: [{ code: "600519", year: 2023, report_type: "annual", status: "skipped", stage: "no_announcements" }] } }) }); });
  expect(screen.getByText("已跳过")).toBeTruthy();
  expect(screen.getByText("无匹配公告")).toBeTruthy();
  expect(screen.getByText(/历史同步失败/)).toBeTruthy();
  expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("1");
  expect(screen.getByText(/成功 0 · 失败 0 · 跳过 1/)).toBeTruthy();
});

it("submits registration with the canonical email callback and shows the mail confirmation state", async () => {
  const user = userEvent.setup();
  mocks.signUp.mockResolvedValue({ data: { session: null }, error: null });
  render(provider(<AuthDialog open onClose={vi.fn()} />));
  await user.click(screen.getByRole("button", { name: "注册账户" }));
  const dialog = screen.getByRole("dialog", { name: "创建研究账户" });
  await user.type(within(dialog).getByLabelText("邮箱"), "team@example.com");
  await user.type(within(dialog).getByLabelText("密码"), "new-test-password");
  await user.click(within(dialog).getByRole("button", { name: "创建账户" }));
  expect(mocks.signUp).toHaveBeenCalledWith({ email: "team@example.com", password: "new-test-password", options: { emailRedirectTo: "https://app.rgt7611lab.dpdns.org/" } });
  expect(await screen.findByRole("status")).toHaveProperty("textContent", "请查收确认邮件，验证邮箱后即可登录。若已注册，可直接返回登录。");
});

it("returns dialog cancellation to the shell without submitting a form", () => {
  const onClose = vi.fn();
  render(provider(<AuthDialog open onClose={onClose} />));
  fireEvent(screen.getByRole("dialog"), new Event("cancel", { bubbles: false, cancelable: true }));
  expect(onClose).toHaveBeenCalledOnce();
  expect(mocks.signIn).not.toHaveBeenCalled();
});

it("lets a completed stream retry an unavailable status refresh without claiming the attachment is missing", async () => {
  const user = userEvent.setup();
  let receive: ((event: StreamEvent) => boolean | void) | undefined;
  mocks.streamJob.mockImplementation(async (_id, _signal, onEvent) => { receive = onEvent; });
  mocks.getJob.mockRejectedValueOnce(new Error("503 unavailable")).mockResolvedValueOnce({ ...completed, download_available: true });
  render(<StreamView snapshot={{ ...completed, status: "running", download_available: undefined }} preview={[]} stocks={[stock]} onTerminal={vi.fn()} onReset={vi.fn()} />);
  act(() => { receive?.({ id: "1", event: "done", data: JSON.stringify({ type: "done", rows: 1, result_path: "result.xlsx", history_saved: true }) }); });
  await screen.findByText("任务已结束，但结果文件状态尚未确认。请重新读取状态。");
  expect(screen.queryByRole("button", { name: "附件不可用" })).toBeNull();
  await user.click(screen.getByRole("button", { name: "刷新附件状态" }));
  const download = await screen.findByRole("button", { name: "下载 xlsx" });
  expect(download.hasAttribute("disabled")).toBe(false);
});

it("cancels password recovery only after Supabase signs out the current session", async () => {
  const user = userEvent.setup(); const finishRecovery = vi.fn(); const onClose = vi.fn();
  let resolveSignOut: ((value: { error: null }) => void) | undefined;
  mocks.signOut.mockImplementation(() => new Promise(resolve => { resolveSignOut = resolve; }));
  render(<AuthContext.Provider value={{ session, ready: true, error: null, recovering: true, finishRecovery }}><AuthDialog open onClose={onClose} /></AuthContext.Provider>);
  await user.click(screen.getByRole("button", { name: "取消并返回登录" }));
  expect(mocks.signOut).toHaveBeenCalledWith({ scope: "local" });
  expect(finishRecovery).not.toHaveBeenCalled(); expect(onClose).not.toHaveBeenCalled();
  await act(async () => { resolveSignOut?.({ error: null }); });
  expect(finishRecovery).toHaveBeenCalledOnce(); expect(onClose).toHaveBeenCalledOnce();
});

it("keeps a failed recovery sign-out visible and lets Escape retry safely", async () => {
  const user = userEvent.setup(); const finishRecovery = vi.fn(); const onClose = vi.fn();
  mocks.signOut.mockResolvedValueOnce({ error: new Error("network failure") }).mockResolvedValueOnce({ error: null });
  render(<AuthContext.Provider value={{ session, ready: true, error: null, recovering: true, finishRecovery }}><AuthDialog open onClose={onClose} /></AuthContext.Provider>);
  await user.click(screen.getByRole("button", { name: "取消并返回登录" }));
  await screen.findByText("暂时无法退出恢复会话，请检查网络后重试取消。");
  expect(finishRecovery).not.toHaveBeenCalled(); expect(onClose).not.toHaveBeenCalled();
  fireEvent(screen.getByRole("dialog"), new Event("cancel", { cancelable: true }));
  await waitFor(() => expect(onClose).toHaveBeenCalledOnce());
  expect(mocks.signOut).toHaveBeenCalledTimes(2);
});

it("shows an in-flight history write as syncing and refreshes its confirmed result", async () => {
  const user = userEvent.setup();
  mocks.getJob.mockResolvedValue({ ...completed, history_saved: true, history_syncing: false });
  render(<StreamView snapshot={{ ...completed, history_saved: false, history_syncing: true }} preview={[]} stocks={[stock]} onTerminal={vi.fn()} onReset={vi.fn()} />);
  expect(screen.getByText("正在同步历史…")).toBeTruthy();
  expect(screen.queryByText(/历史同步失败/)).toBeNull();
  expect(screen.queryByRole("button", { name: "重试同步" })).toBeNull();
  await user.click(screen.getByRole("button", { name: "刷新同步状态" }));
  await waitFor(() => expect(screen.queryByText("正在同步历史…")).toBeNull());
  expect(mocks.getJob).toHaveBeenCalledWith(completed.id);
});

it("opens an older saved batch with server company names while the current selection is empty", async () => {
  const user = userEvent.setup();
  const named = { ...completed, spec: { ...completed.spec, company_names: { "600519": "贵州茅台" } } };
  mocks.listJobs.mockResolvedValue({ items: [named], total: 1 });
  mocks.getJob.mockResolvedValue(named);
  window.location.hash = "#/history";
  render(provider(<App />, true));
  const history = await screen.findByRole("table", { name: "已保存的分析任务" });
  expect(await within(history).findByText("贵州茅台")).toBeTruthy();
  expect(within(history).getAllByText("600519")).toHaveLength(1);
  await user.click(screen.getByRole("button", { name: "查看" }));
  const task = await screen.findByRole("table", { name: "当前批次逐份报告状态" });
  expect(within(task).getByText("贵州茅台")).toBeTruthy();
  expect(within(task).getAllByText("600519")).toHaveLength(1);
  const configuration = screen.getByRole("region", { name: "当前任务配置" });
  expect(within(configuration).getByText("贵州茅台")).toBeTruthy();
  expect(within(configuration).getByText("2023")).toBeTruthy();
  expect(screen.queryByRole("combobox")).toBeNull();
  expect(screen.queryByRole("button", { name: "移除 贵州茅台" })).toBeNull();
  expect(mocks.streamJob).not.toHaveBeenCalled();
});

it("uses the saved name over draft labels and falls back to a single code for unresolved companies", () => {
  const snapshot = { ...completed, spec: { ...completed.spec, company_names: { "600519": "贵州茅台" } } };
  const props = { preview: [], stocks: [{ ...stock, name: "当前配置中的其他名称" }], onTerminal: vi.fn(), onReset: vi.fn() };
  const view = render(<StreamView {...props} snapshot={snapshot} />);
  expect(screen.getByText("贵州茅台")).toBeTruthy();
  expect(screen.queryByText("当前配置中的其他名称")).toBeNull();
  view.unmount();
  render(<StreamView {...props} snapshot={completed} />);
  expect(screen.getAllByText("600519")).toHaveLength(1);
  expect(screen.queryByText("当前配置中的其他名称")).toBeNull();
});

it("summarizes named and unresolved companies without repeating codes in history", async () => {
  const mixed = { ...completed, spec: { ...completed.spec, company_codes: ["600519", "600309", "000001"], company_names: { "600519": "贵州茅台" } } };
  mocks.listJobs.mockResolvedValue({ items: [mixed], total: 1 });
  render(<HistoryView onOpen={vi.fn()} onRerun={vi.fn()} onDeleted={vi.fn()} />);
  const title = await screen.findByText("贵州茅台 · 600309 等 3 家");
  const cell = title.closest("td")!;
  expect(within(cell).getByText("600519")).toBeTruthy();
  expect(cell.textContent?.match(/600309/g)).toHaveLength(1);
});

it("keeps a local result downloadable after cloud upload fails and confirms durable storage on refresh", async () => {
  const user = userEvent.setup();
  mocks.getJob.mockResolvedValue({ ...completed, download_available: true, artifact_status: "stored", artifact_durable: true });
  render(<StreamView snapshot={{ ...completed, download_available: true, artifact_status: "failed", artifact_durable: false }} preview={[]} stocks={[]} onTerminal={vi.fn()} onReset={vi.fn()} />);
  expect(screen.getByRole("alert").textContent).toContain("请及时下载当前文件");
  expect(screen.queryByText("结果文件已保存到云端，可从历史记录下载。")).toBeNull();
  await user.click(screen.getByRole("button", { name: "下载 xlsx" }));
  expect(mocks.downloadResult).toHaveBeenCalledWith(completed.id);
  await user.click(screen.getByRole("button", { name: "刷新附件状态" }));
  expect(await screen.findByText("结果文件已保存到云端，可从历史记录下载。")).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});

it("distinguishes pending uploads from missing artifacts without enabling an unavailable download", async () => {
  const user = userEvent.setup();
  mocks.getJob.mockResolvedValue({ ...completed, artifact_status: "missing", artifact_durable: false });
  render(<StreamView snapshot={{ ...completed, artifact_status: "pending", artifact_durable: false }} preview={[]} stocks={[]} onTerminal={vi.fn()} onReset={vi.fn()} />);
  expect(screen.getByRole("button", { name: "正在保存附件…" }).hasAttribute("disabled")).toBe(true);
  expect(screen.queryByText(/结果文件已缺失/)).toBeNull();
  await user.click(screen.getByRole("button", { name: "刷新附件状态" }));
  expect(await screen.findByText("这条记录的结果文件已缺失。历史仍保留，可重新运行分析。")).toBeTruthy();
  expect(screen.getByRole("button", { name: "附件已缺失" }).hasAttribute("disabled")).toBe(true);
  expect(mocks.downloadResult).not.toHaveBeenCalled();
});

it("shows durable history downloads separately from legacy missing files", async () => {
  const user = userEvent.setup();
  const stored = { ...completed, id: "cloud-job", download_available: true, artifact_status: "stored", artifact_durable: true };
  const missing = { ...completed, id: "old-job", artifact_status: "missing", artifact_durable: false };
  mocks.listJobs.mockResolvedValue({ items: [stored, missing], total: 2 });
  render(<HistoryView onOpen={vi.fn()} onRerun={vi.fn()} onDeleted={vi.fn()} />);
  expect(await screen.findByText("云端已保存")).toBeTruthy();
  expect(screen.getByText("附件已缺失")).toBeTruthy();
  expect(screen.getAllByRole("button", { name: "下载" })).toHaveLength(1);
  await user.click(screen.getByRole("button", { name: "下载" }));
  expect(mocks.downloadResult).toHaveBeenCalledWith("cloud-job");
});

it.each([410, 503])("refreshes the attachment after download HTTP %s without assuming that storage is missing", async status => {
  const user = userEvent.setup();
  const stored: JobSnapshot = { ...completed, download_available: true, artifact_status: "stored", artifact_durable: true };
  mocks.downloadResult.mockRejectedValueOnce(Object.assign(new Error(status === 410 ? "结果文件已过期或不可用。" : "服务暂不可用，请稍后重试。"), { status })).mockResolvedValue(undefined);
  mocks.getJob.mockResolvedValue(status === 410 ? { ...completed, artifact_status: "missing", artifact_durable: false } : stored);
  render(<StreamView snapshot={stored} preview={[]} stocks={[]} onTerminal={vi.fn()} onReset={vi.fn()} />);
  await user.click(screen.getByRole("button", { name: "下载 xlsx" }));
  expect(screen.queryByText("结果文件已保存到云端，可从历史记录下载。")).toBeNull();
  expect(screen.queryByText(/结果文件已缺失/)).toBeNull();
  expect(screen.getByRole("button", { name: "结果状态待确认" }).hasAttribute("disabled")).toBe(true);
  await user.click(screen.getByRole("button", { name: "刷新附件状态" }));
  expect(mocks.getJob).toHaveBeenCalledWith(completed.id);
  if (status === 410) {
    expect(await screen.findByText("这条记录的结果文件已缺失。历史仍保留，可重新运行分析。")).toBeTruthy();
    expect(screen.getByRole("button", { name: "附件已缺失" }).hasAttribute("disabled")).toBe(true);
  } else {
    expect(await screen.findByText("结果文件已保存到云端，可从历史记录下载。")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "下载 xlsx" }));
    expect(mocks.downloadResult).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("alert")).toBeNull();
  }
});

it("reruns a saved batch once and immediately opens a fresh task without copying old results", async () => {
  const named = { ...completed, can_rerun: true, spec: { ...completed.spec, company_names: { "600519": "贵州茅台" }, years: [2021, 2023], report_types: ["annual", "semi_annual"], financial_data_source: "akshare" as const, financial_data_csv: null, delete_pdf: false, save_parsed_text: true } };
  mocks.listJobs.mockResolvedValue({ items: [named], total: 1 });
  let resolve: ((value: { job_id: string; status: "pending" }) => void) | undefined;
  mocks.rerunJob.mockImplementation(() => new Promise(done => { resolve = done; }));
  window.location.hash = "#/history";
  render(provider(<App />, true));
  const rerun = await screen.findByRole("button", { name: "重新运行" });
  fireEvent.click(rerun); fireEvent.click(rerun);
  expect(mocks.rerunJob).toHaveBeenCalledExactlyOnceWith(completed.id);
  expect(screen.getByRole("button", { name: "删除" }).hasAttribute("disabled")).toBe(true);
  await act(async () => { resolve?.({ job_id: "new-job", status: "pending" }); });
  const table = await screen.findByRole("table", { name: "当前批次逐份报告状态" });
  expect(within(table).getAllByText("贵州茅台")).toHaveLength(4);
  expect(within(table).getAllByText("等待中")).toHaveLength(4);
  const configuration = screen.getByRole("region", { name: "当前任务配置" });
  for (const value of ["贵州茅台", "2021", "2023", "年报", "半年报", "包含财务指标（TNI 创新度）", "数据来源：AKShare 年度财务数据"]) expect(within(configuration).getByText(value)).toBeTruthy();
  expect(within(configuration).queryByText("2022")).toBeNull();
  expect(configuration.querySelector(".configuration-submit")?.textContent).toContain("共 4 份报告");
  expect(screen.queryByRole("spinbutton")).toBeNull();
  expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("0");
  expect(loadActiveJobId("user-a")).toBe("new-job");
  expect(mocks.createJob).not.toHaveBeenCalled();
  expect(mocks.deleteJob).not.toHaveBeenCalled();
  expect(mocks.getJob).not.toHaveBeenCalled();
});

it("keeps a refused rerun visible and lets the user retry", async () => {
  const user = userEvent.setup();
  const onRerun = vi.fn().mockRejectedValue(new ApiError(429, "busy"));
  mocks.listJobs.mockResolvedValue({ items: [completed], total: 1 });
  render(<HistoryView onOpen={vi.fn()} onRerun={onRerun} onDeleted={vi.fn()} />);
  await user.click(await screen.findByRole("button", { name: "重新运行" }));
  expect(await screen.findByRole("alert")).toHaveProperty("textContent", "分析服务正忙，请稍后重试。");
  expect(screen.getByText("600519")).toBeTruthy();
  expect(screen.getByRole("button", { name: "重新运行" }).hasAttribute("disabled")).toBe(false);
});

it("blocks incompatible history actions and explains why a batch cannot be rerun", async () => {
  mocks.listJobs.mockResolvedValue({ items: [
    { ...completed, id: "deleting-job", deletion_pending: true, download_available: true },
    { ...completed, id: "running-job", status: "running" },
    { ...completed, id: "legacy-job", can_rerun: false, rerun_unavailable_reason: "旧记录缺少完整配置，请新建分析。" },
  ], total: 3 });
  render(<HistoryView onOpen={vi.fn()} onRerun={vi.fn()} onDeleted={vi.fn()} />);
  const deleting = (await screen.findByText("批次 deleting")).closest("tr")!;
  for (const name of ["查看", "下载", "重新运行"]) expect(within(deleting).getByRole("button", { name }).hasAttribute("disabled")).toBe(true);
  expect(within(deleting).getByRole("button", { name: "重试删除" }).hasAttribute("disabled")).toBe(false);
  const running = screen.getByText("批次 running-").closest("tr")!;
  for (const name of ["重新运行", "删除"]) expect(within(running).getByRole("button", { name }).hasAttribute("disabled")).toBe(true);
  expect(screen.getByText("旧记录缺少完整配置，请新建分析。")).toBeTruthy();
});

it("confirms the company, years and irreversible attachment removal, and lets Escape cancel with focus return", async () => {
  const user = userEvent.setup();
  mocks.listJobs.mockResolvedValue({ items: [{ ...completed, spec: { ...completed.spec, company_names: { "600519": "贵州茅台" } } }], total: 1 });
  render(<HistoryView onOpen={vi.fn()} onRerun={vi.fn()} onDeleted={vi.fn()} />);
  const trigger = await screen.findByRole("button", { name: "删除" });
  await user.click(trigger);
  const dialog = screen.getByRole("dialog", { name: "删除这条分析记录？" });
  expect(within(dialog).getByText("贵州茅台（600519）")).toBeTruthy();
  expect(within(dialog).getByText("2023 · 年报")).toBeTruthy();
  expect(within(dialog).getByText(/结果附件将永久删除，无法恢复/)).toBeTruthy();
  expect(document.activeElement).toBe(within(dialog).getByRole("button", { name: "取消" }));
  fireEvent(dialog, new Event("cancel", { cancelable: true }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.activeElement).toBe(trigger);
  expect(mocks.deleteJob).not.toHaveBeenCalled();
});

it("retains a failed deletion and retries cleanup before removing the record", async () => {
  const user = userEvent.setup(); const onDeleted = vi.fn();
  mocks.listJobs.mockResolvedValueOnce({ items: [completed], total: 1 }).mockResolvedValueOnce({ items: [{ ...completed, deletion_pending: true }], total: 1 }).mockResolvedValue({ items: [], total: 0 });
  mocks.deleteJob.mockRejectedValueOnce(new ApiError(503, "storage unavailable")).mockResolvedValue(undefined);
  render(<HistoryView onOpen={vi.fn()} onRerun={vi.fn()} onDeleted={onDeleted} />);
  await user.click(await screen.findByRole("button", { name: "删除" }));
  await user.click(screen.getByRole("button", { name: "删除记录及附件" }));
  const dialog = screen.getByRole("dialog");
  expect(await within(dialog).findByRole("alert")).toHaveProperty("textContent", "删除未完成。服务暂不可用，请稍后重试。");
  expect(screen.getByText("批次 saved-jo")).toBeTruthy();
  expect(onDeleted).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "查看" }).hasAttribute("disabled")).toBe(true);
  await user.click(within(dialog).getByRole("button", { name: "重试删除" }));
  expect(await screen.findByText("还没有分析记录")).toBeTruthy();
  expect(onDeleted).toHaveBeenCalledExactlyOnceWith(completed.id);
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.activeElement).toBe(screen.getByRole("heading", { name: "分析记录" }));
});

it("falls back to the previous page after deleting the last row on a later page", async () => {
  const user = userEvent.setup();
  const firstPage = Array.from({ length: 20 }, (_, index) => ({ ...completed, id: `first-${index}` }));
  mocks.listJobs.mockResolvedValueOnce({ items: firstPage, total: 21 }).mockResolvedValueOnce({ items: [completed], total: 21 }).mockResolvedValueOnce({ items: [], total: 20 }).mockResolvedValue({ items: firstPage, total: 20 });
  mocks.deleteJob.mockResolvedValue(undefined);
  render(<HistoryView onOpen={vi.fn()} onRerun={vi.fn()} onDeleted={vi.fn()} />);
  await screen.findByText("21 个研究批次");
  await user.click(screen.getByRole("button", { name: "下一页" }));
  await user.click(await screen.findByRole("button", { name: "删除" }));
  await user.click(screen.getByRole("button", { name: "删除记录及附件" }));
  expect(await screen.findByText("20 个研究批次")).toBeTruthy();
  expect(screen.getByText("第 1 页")).toBeTruthy();
  expect(mocks.listJobs.mock.calls.map(call => call[0])).toEqual([0, 20, 20, 0]);
});

it.each([true, false])("only accepts a delete 404 after the refreshed list confirms absence: %s", async absent => {
  const user = userEvent.setup(); const onDeleted = vi.fn();
  mocks.listJobs.mockResolvedValueOnce({ items: [completed], total: 1 }).mockResolvedValue({ items: absent ? [] : [completed], total: absent ? 0 : 1 });
  mocks.deleteJob.mockRejectedValue(new ApiError(404, "not found"));
  render(<HistoryView onOpen={vi.fn()} onRerun={vi.fn()} onDeleted={onDeleted} />);
  await user.click(await screen.findByRole("button", { name: "删除" }));
  await user.click(screen.getByRole("button", { name: "删除记录及附件" }));
  if (absent) { expect(await screen.findByText("记录及附件已删除。")).toBeTruthy(); expect(onDeleted).toHaveBeenCalledWith(completed.id); }
  else { expect(await screen.findByRole("alert")).toHaveProperty("textContent", "删除未完成。未找到这条记录，请刷新后重试。"); expect(onDeleted).not.toHaveBeenCalled(); }
});

it("clears the deleted restored snapshot and its account-scoped local storage entry", async () => {
  const user = userEvent.setup();
  saveActiveJobId(completed.id, "user-a");
  mocks.getJob.mockResolvedValue(completed);
  mocks.listJobs.mockResolvedValueOnce({ items: [completed], total: 1 }).mockResolvedValue({ items: [], total: 0 });
  mocks.deleteJob.mockResolvedValue(undefined);
  window.location.hash = "#/history";
  render(provider(<App />, true));
  await user.click(await screen.findByRole("button", { name: "删除" }));
  await user.click(screen.getByRole("button", { name: "删除记录及附件" }));
  await screen.findByText("记录及附件已删除。");
  expect(loadActiveJobId("user-a")).toBeNull();
  await user.click(screen.getByRole("link", { name: "年报分析" }));
  expect(await screen.findByRole("heading", { name: "新建年报分析" })).toBeTruthy();
  expect(screen.queryByText("批次 saved-jo")).toBeNull();
});

it("does not restore a download surface for a record awaiting deletion cleanup", async () => {
  saveActiveJobId(completed.id, "user-a");
  mocks.getJob.mockResolvedValue({ ...completed, deletion_pending: true, download_available: true });
  render(provider(<App />, true));
  expect(await screen.findByText("这条记录的删除尚未完成，请到“我的记录”重试删除。")).toBeTruthy();
  expect(loadActiveJobId("user-a")).toBeNull();
  expect(screen.queryByRole("button", { name: "下载 xlsx" })).toBeNull();
  expect(screen.queryByRole("button", { name: "重试恢复" })).toBeNull();
  expect(mocks.streamJob).not.toHaveBeenCalled();
});

it("shows a historical specification while keeping the research draft intact for a new analysis", async () => {
  const user = userEvent.setup();
  const historical: JobSummary = { ...completed, spec: { company_codes: ["600309"], company_names: { "600309": "万华化学" }, years: [2020, 2023], report_types: ["quarterly"], financial_data_source: "none", financial_data_csv: null } };
  mocks.listJobs.mockResolvedValue({ items: [historical], total: 1 });
  mocks.getJob.mockResolvedValue(historical);
  render(provider(<App />, true));
  await user.type(screen.getByRole("combobox"), "茅台");
  await user.click(await screen.findByRole("button", { name: /600519.*贵州茅台.*SH/ }));
  fireEvent.change(screen.getByRole("spinbutton", { name: "起始年份" }), { target: { value: "2022" } });
  fireEvent.change(screen.getByRole("spinbutton", { name: "结束年份" }), { target: { value: "2024" } });
  await user.click(screen.getByRole("checkbox", { name: /TNI 创新度/ }));
  await user.click(screen.getByRole("link", { name: "我的记录" }));
  await user.click(await screen.findByRole("button", { name: "查看" }));
  const configuration = await screen.findByRole("region", { name: "当前任务配置" });
  for (const value of ["万华化学", "2020", "2023", "季报", "不含财务指标"]) expect(within(configuration).getByText(value)).toBeTruthy();
  expect(within(configuration).queryByText("贵州茅台")).toBeNull();
  expect(screen.queryByRole("spinbutton")).toBeNull();
  await user.click(screen.getByRole("button", { name: "新分析" }));
  expect(screen.queryByRole("region", { name: "当前任务配置" })).toBeNull();
  expect(screen.getByRole("button", { name: "移除 贵州茅台" })).toBeTruthy();
  expect(screen.getByRole("spinbutton", { name: "起始年份" })).toHaveProperty("value", "2022");
  expect(screen.getByRole("spinbutton", { name: "结束年份" })).toHaveProperty("value", "2024");
  expect(screen.getByRole("checkbox", { name: /TNI 创新度/ })).toHaveProperty("checked", true);
  expect(loadActiveJobId("user-a")).toBeNull();
});

it("restores the saved task configuration on reload and returns to a blank draft after reset", async () => {
  const user = userEvent.setup();
  saveActiveJobId(completed.id, "user-a");
  mocks.getJob.mockResolvedValue({ ...completed, spec: { ...completed.spec, company_names: { "600519": "贵州茅台" }, years: [2021, 2023] } });
  render(provider(<App />, true));
  const configuration = await screen.findByRole("region", { name: "当前任务配置" });
  expect(within(configuration).getByText("贵州茅台")).toBeTruthy();
  expect(within(configuration).getByText("2021")).toBeTruthy();
  expect(within(configuration).getByText("2023")).toBeTruthy();
  expect(within(configuration).queryByText("2022")).toBeNull();
  await user.click(screen.getByRole("button", { name: "新分析" }));
  expect(screen.getByRole("combobox")).toHaveProperty("value", "");
  expect(screen.queryByRole("button", { name: "移除 贵州茅台" })).toBeNull();
  expect(loadActiveJobId("user-a")).toBeNull();
});

it("shows financial metric settings without exposing stored paths or inventing missing settings", () => {
  const view = render(<TaskConfiguration spec={{ ...completed.spec, financial_data_csv: "/private/financial.csv", financial_data_source: "akshare" }} />);
  expect(screen.getByText("包含财务指标（TNI 创新度）")).toBeTruthy();
  expect(screen.getByText("数据来源：已配置财务数据文件")).toBeTruthy();
  expect(screen.queryByText("数据来源：AKShare 年度财务数据")).toBeNull();
  expect(document.body.textContent).not.toContain("/private/");
  view.rerender(<TaskConfiguration spec={{ ...completed.spec, financial_data_source: "none", financial_data_csv: null }} />);
  expect(screen.getByText("不含财务指标")).toBeTruthy();
  view.rerender(<TaskConfiguration spec={completed.spec} />);
  expect(screen.getByText("是否附财务指标未记录")).toBeTruthy();
  expect(screen.getAllByText("600519")).toHaveLength(1);
});

it("filters only this page by all terms, including hidden companies and normalized batch IDs", async () => {
  const user = userEvent.setup();
  const named = {
    ...completed, id: "abc-z905",
    spec: { ...completed.spec, company_codes: ["600001", "600002", "600519"],
      company_names: { "600519": "贵州茅台", "699999": "不在当前批次" } },
  };
  mocks.listJobs.mockResolvedValueOnce({ items: [completed, named], total: 21 })
    .mockResolvedValueOnce({ items: [{ ...completed, id: "last-job" }], total: 21 });
  render(provider(<HistoryView onOpen={vi.fn()} onDeleted={vi.fn()} onRerun={vi.fn()} />));
  await screen.findByText("批次 abc-z905");
  const input = screen.getByRole("searchbox");
  await user.type(input, "ＡＢＣ　茅台 ２０２３ 600519");
  expect(screen.getByText("本页匹配 1 / 2 个批次")).toBeTruthy();
  expect(screen.queryByText("批次 saved-jo")).toBeNull();
  await user.clear(input);
  await user.type(input, "不在当前批次");
  expect(screen.getByText("本页没有匹配的记录")).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "清除筛选" }));
  expect(screen.getByText("批次 saved-jo")).toBeTruthy();
  await user.type(input, "ABC");
  expect(mocks.listJobs).toHaveBeenCalledTimes(1);
  await user.click(screen.getByRole("button", { name: "下一页" }));
  expect(await screen.findByText("批次 last-job")).toBeTruthy();
  expect((input as HTMLInputElement).value).toBe("");
  expect(mocks.listJobs).toHaveBeenCalledTimes(2);
});

it("keeps the form usable if another tab removes the saved job before retry", async () => {
  const user = userEvent.setup();
  saveActiveJobId(completed.id, "user-a");
  mocks.getJob.mockRejectedValue(new Error("读取超时"));
  render(provider(<App />, true));
  const retry = await screen.findByRole("button", { name: "重试恢复" });
  saveActiveJobId(null, "user-a");
  await user.click(retry);
  expect(screen.queryByText("正在恢复上次的研究任务…")).toBeNull();
  expect(screen.getByRole("combobox").matches(":disabled")).toBe(false);
  expect(mocks.getJob).toHaveBeenCalledTimes(1);
});
