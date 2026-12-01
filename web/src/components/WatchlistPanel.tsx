import { useEffect, useState } from "react";
import { useAuth } from "@/lib/authContext";
import { getWatchlist, removeWatchlistStock, saveWatchlistStock } from "@/lib/api";
import type { Stock } from "@/lib/stocks";

// A compact saved research list, visually subordinate to the live company
// picker. Native buttons preserve keyboard access; a failed write keeps data.
export function WatchlistPanel({ selected, onSelect, onAuthRequest }: { selected: Stock[]; onSelect(stock: Stock): void; onAuthRequest(): void }) {
  const { session } = useAuth();
  const [items, setItems] = useState<Stock[]>([]);
  const [loading, setLoading] = useState(!!session);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const [lastRemoved, setLastRemoved] = useState<Stock | null>(null);
  useEffect(() => {
    if (!session) return;
    const controller = new AbortController();
    void getWatchlist(controller.signal).then(data => { if (!controller.signal.aborted) { setItems(data.items); setError(null); } })
      .catch(err => { if (!controller.signal.aborted) setError(err instanceof Error ? err.message : "自选加载失败"); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [session, revision]);
  const unsaved = selected.filter(stock => !items.some(item => item.code === stock.code));
  async function mutate(action: () => Promise<void>) {
    setBusy(true); setError(null);
    try { await action(); const data = await getWatchlist(); setItems(data.items); return true; }
    catch (err) { setError(err instanceof Error ? err.message : "保存失败，请重试。"); setRevision(value => value + 1); return false; }
    finally { setBusy(false); }
  }
  return <section className="watchlist" aria-label="自选公司">
    <div className="flex items-center justify-between gap-2"><h3>自选公司</h3><button type="button" className="text-action" disabled={busy || (!!session && !unsaved.length)} onClick={() => { if (!session) onAuthRequest(); else void mutate(async () => { for (const stock of unsaved) await saveWatchlistStock(stock.code); }); }}>{busy ? "保存中…" : "收藏已选公司"}</button></div>
    {!session ? <button type="button" className="watchlist-hint" onClick={onAuthRequest}>登录后保存自选，下次继续研究 <span aria-hidden="true">↗</span></button>
      : loading ? <p role="status" className="watchlist-hint">正在读取自选…</p>
      : !items.length ? <p className="watchlist-hint">还没有自选。选好公司后，点击右上方收藏。</p>
      : <ul className="watchlist-items">{items.map(stock => <li key={stock.code}><button type="button" disabled={stock.supported === false || busy} onClick={() => onSelect(stock)} title={`选择 ${stock.name}`}><span>{stock.name}</span><span className="font-mono text-[11px] text-fg-3">{stock.code}</span></button><button type="button" className="watchlist-remove" disabled={busy} aria-label={`从自选移除 ${stock.name}`} onClick={() => void mutate(() => removeWatchlistStock(stock.code)).then(saved => { if (saved) setLastRemoved(stock); })}>×</button></li>)}</ul>}
    {lastRemoved && !items.some(item => item.code === lastRemoved.code) && <div className="mt-2 flex items-center gap-2 text-xs text-fg-3"><p role="status">已移除 {lastRemoved.name}</p><button type="button" className="text-action" disabled={busy} onClick={() => void mutate(() => saveWatchlistStock(lastRemoved.code)).then(saved => { if (saved) setLastRemoved(null); })}>撤销</button></div>}
    {error && <div className="mt-2 flex items-start gap-2"><p role="alert" className="min-w-0 flex-1 text-xs text-red-700">{error}</p><button type="button" className="text-action shrink-0" onClick={() => { setLoading(true); setRevision(value => value + 1); }}>重试</button></div>}
  </section>;
}
