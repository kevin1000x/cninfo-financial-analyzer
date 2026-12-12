export interface Stock { code: string; name: string; market: string; pinyin?: string; supported?: boolean }
export interface StockSearch { items: Stock[]; total: number; updated_at: string | null; stale: boolean }

const unavailable = "股票目录暂不可用，可先使用批量代码粘贴。";

function waitToRetry(signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    signal.throwIfAborted();
    const cancel = () => {
      clearTimeout(timer);
      reject(signal.reason);
    };
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", cancel);
      resolve();
    }, 800);
    signal.addEventListener("abort", cancel, { once: true });
  });
}

export async function searchStocks(query: string, signal?: AbortSignal): Promise<StockSearch> {
  const url = `/api/proxy/stocks?q=${encodeURIComponent(query.trim())}&limit=20`;
  // One deadline covers both catalogue GETs, the retry delay and reading the response.
  const deadline = new AbortController();
  const request = signal ? AbortSignal.any([signal, deadline.signal]) : deadline.signal;
  const timer = setTimeout(() => deadline.abort(new Error("查询超时，请重试或批量粘贴股票代码。")), 25_000);
  try {
    for (let attempt = 0; attempt < 2; attempt++) {
      if (attempt) await waitToRetry(request);
      request.throwIfAborted();
      try {
        const response = await fetch(url, { signal: request });
        if (response.ok) return await response.json() as StockSearch;
        if (![502, 503, 504].includes(response.status)) break;
      } catch (error) {
        request.throwIfAborted();
        // Fetch signals network errors with TypeError. Do not retry malformed JSON.
        if (!(error instanceof TypeError)) break;
      }
    }
    throw new Error(unavailable);
  } finally {
    clearTimeout(timer);
  }
}

export function parseStockCodes(raw: string): { valid: string[]; invalid: string[] } {
  const tokens = raw.split(/[\s,，;；、]+/).filter(Boolean);
  return { valid: [...new Set(tokens.filter(t => /^\d{6}$/.test(t)))], invalid: tokens.filter(t => !/^\d{6}$/.test(t)) };
}
