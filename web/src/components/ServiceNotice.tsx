import { useEffect, useState } from "react";
import { Icon } from "./Icon";

type Phase = "checking" | "slow" | "ready" | "unavailable";

// A single bounded check on entry. Never schedule periodic keep-alive traffic
// or use readiness as permission to re-submit a mutation.
export function ServiceNotice() {
  const [phase, setPhase] = useState<Phase>("checking");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    let pending: ReturnType<typeof setTimeout>;
    const slow = setTimeout(() => setPhase("slow"), 3000);
    const finish = (state: Phase) => {
      clearTimeout(slow);
      setPhase(state);
    };
    async function probe(attempt: number) {
      const timeout = AbortSignal.timeout(12_000);
      try {
        const response = await fetch("/api/proxy/readyz", {
          signal: AbortSignal.any([signal, timeout]), cache: "no-store", credentials: "omit",
        });
        if (signal.aborted) return;
        if (response.ok) {
          const data: unknown = await response.json();
          if (signal.aborted) return;
          if (data && typeof data === "object" && "ready" in data && data.ready === true) {
            finish("ready");
            return;
          }
        } else if (response.status < 500) {
          finish("unavailable");
          return;
        }
      } catch {
        if (signal.aborted) return;
      }
      if (attempt === 2) finish("unavailable");
      else pending = setTimeout(() => void probe(attempt + 1), 1000 * 2 ** attempt);
    }
    pending = setTimeout(() => void probe(0), 100);
    return () => { controller.abort(); clearTimeout(pending); clearTimeout(slow); };
  }, [revision]);

  if (phase === "ready" || (phase === "checking" && !revision)) return null;
  return <aside className="service-notice" role="status">
    <Icon name="info" />
    {phase === "unavailable" ? <>
      <span>暂时无法确认分析服务已就绪。可以先填写配置，已有任务请到“我的记录”查看。</span>
      <button type="button" className="text-action" onClick={() => {
        setPhase("checking");
        setRevision(n => n + 1);
      }}>重新检查</button>
    </> : <span>正在连接分析服务，首次启动可能需要几十秒。可以先填写配置。</span>}
  </aside>;
}
