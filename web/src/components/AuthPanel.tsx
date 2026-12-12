import { Icon } from "./Icon";
import { useEffect, useId, useRef, useState } from "react";
import { supabase, AUTH_REDIRECT_URL } from "@/lib/auth";
import { useAuth } from "@/lib/authContext";
import { Button, Logomark } from "./ui";

// Native dialog owns focus trapping, Escape and focus return. The account
// surface floats over the workbench instead of taking a permanent column.
export function AuthDialog({ open, onClose }: { open: boolean; onClose(): void }) {
  const { session, ready, error: sessionError, recovering, finishRecovery } = useAuth();
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const [mode, setMode] = useState<"login" | "register" | "recover">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [visible, setVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if ((open || recovering) && !element.open) element.showModal();
    else if (!open && !recovering && element.open) element.close();
  }, [open, recovering]);
  function close() {
    if (busy) return;
    if (recovering) { void cancelRecovery(); return; }
    setPassword(""); setVisible(false); onClose();
  }
  async function cancelRecovery() {
    if (!supabase || busy) return;
    setBusy(true); setError(null);
    try {
      const { error } = await supabase.auth.signOut({ scope: "local" });
      if (error) throw error;
      setPassword(""); setVisible(false); setMode("login"); setMessage(null);
      finishRecovery(); onClose();
    } catch {
      setError("暂时无法退出恢复会话，请检查网络后重试取消。");
    } finally { setBusy(false); }
  }
  function switchMode(next: typeof mode) { setMode(next); setPassword(""); setError(null); setMessage(null); }
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!supabase || busy) return;
    setBusy(true); setMessage(null); setError(null);
    try {
      if (recovering) {
        const { error } = await supabase.auth.updateUser({ password });
        if (error) throw error;
        finishRecovery(); setPassword(""); setMessage("密码已更新。"); onClose(); return;
      }
      if (mode === "recover") {
        const { error } = await supabase.auth.resetPasswordForEmail(email.trim(), { redirectTo: AUTH_REDIRECT_URL });
        if (error) throw error;
        setMessage("如果该邮箱已注册，将收到重设密码邮件。请从邮件链接返回这里设置新密码。"); return;
      }
      const result = mode === "login"
        ? await supabase.auth.signInWithPassword({ email: email.trim(), password })
        : await supabase.auth.signUp({ email: email.trim(), password, options: { emailRedirectTo: AUTH_REDIRECT_URL } });
      if (result.error) throw result.error;
      setPassword("");
      if (result.data.session) onClose();
      else setMessage("请查收确认邮件，验证邮箱后即可登录。若已注册，可直接返回登录。");
    } catch (err) { setError(err instanceof Error ? err.message : "账户操作失败，请重试。"); }
    finally { setBusy(false); }
  }
  async function signOut() {
    if (!supabase || busy) return;
    setBusy(true); setError(null);
    try { const { error } = await supabase.auth.signOut(); if (error) throw error; onClose(); }
    catch (err) { setError(err instanceof Error ? err.message : "退出失败，请重试。"); }
    finally { setBusy(false); }
  }
  const title = recovering ? "设置新密码" : session ? "研究账户" : mode === "register" ? "创建研究账户" : mode === "recover" ? "找回密码" : "登录工作台";
  return <dialog ref={dialog} className="account-dialog" aria-labelledby={titleId} onCancel={event => { if (busy || recovering) event.preventDefault(); close(); }} onClick={event => { if (event.target === event.currentTarget && !recovering) close(); }}>
    <div className="account-content">
      <button type="button" className="dialog-close" onClick={close} disabled={busy} aria-label={recovering ? "取消密码恢复并退出会话" : "关闭账户弹窗"}><Icon name="close" size={18} /></button>
      <div className="account-heading"><Logomark className="mx-auto mb-4 h-9 w-9" /><h2 id={titleId}>{title}</h2><p>{session && !recovering ? "你的研究清单与分析记录" : mode === "recover" && !recovering ? "通过邮箱安全重设密码" : "保存研究，随时继续"}</p></div>
      {session && !recovering ? <div><p className="account-email">{session.user.email}</p><p className="my-5 text-sm leading-relaxed text-fg-3">任务历史和自选公司仅对当前账户可见。</p><Button className="w-full" onClick={() => void signOut()} disabled={busy}>{busy ? "退出中…" : "退出登录"}</Button></div>
        : !supabase ? <p role="status" className="scope-note">登录服务尚未配置。可以先浏览工作台和公司目录。</p>
        : <form onSubmit={submit} className="space-y-5">
          {!recovering && <label className="block text-sm font-medium">邮箱<input className="field-input mt-2" name="email" spellCheck={false} autoComplete="email" type="email" required value={email} onChange={event => setEmail(event.target.value)} placeholder="name@example.com" disabled={busy || !ready} /></label>}
          {(recovering || mode !== "recover") && <div className="text-sm font-medium"><label htmlFor={titleId + "-password"}>{recovering ? "新密码" : "密码"}</label><span className="password-input mt-2"><input id={titleId + "-password"} name="password" className="field-input" autoComplete={mode === "login" && !recovering ? "current-password" : "new-password"} type={visible ? "text" : "password"} required minLength={recovering || mode === "register" ? 8 : undefined} value={password} onChange={event => setPassword(event.target.value)} placeholder={recovering || mode === "register" ? "至少 8 位" : "输入密码"} disabled={busy || !ready} /><button type="button" aria-label={visible ? "隐藏密码" : "显示密码"} aria-pressed={visible} onClick={() => setVisible(value => !value)}>{visible ? "隐藏" : "显示"}</button></span></div>}
          <Button type="submit" variant="primary" className="w-full" disabled={busy || !ready}>{busy ? "处理中…" : recovering ? "保存新密码" : mode === "register" ? "创建账户" : mode === "recover" ? "发送重设邮件" : "登录"}</Button>
          {recovering && <Button type="button" variant="ghost" className="w-full" disabled={busy} onClick={() => void cancelRecovery()}>取消并返回登录</Button>}
          {!recovering && <div className="account-links"><button type="button" className="text-action" disabled={busy} onClick={() => switchMode(mode === "login" ? "register" : "login")}>{mode === "login" ? "注册账户" : "返回登录"}</button>{mode === "login" && <button type="button" className="text-action text-fg-3" disabled={busy} onClick={() => switchMode("recover")}>忘记密码</button>}</div>}
        </form>}
      {(error || sessionError) && <p role="alert" className="inline-error mt-4">{error || sessionError}</p>}
      {message && <p role="status" className="mt-4 text-sm leading-relaxed text-accent">{message}</p>}
    </div>
  </dialog>;
}
