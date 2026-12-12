import type { JobSummary } from "./types";

export function filterHistory(items: JobSummary[], query: string): JobSummary[] {
  const norm = (s: string) => s.normalize("NFKC").toLowerCase();
  const terms = norm(query).split(/\s+/).filter(Boolean);
  if (!terms.length) return items.slice();

  return items.filter(({ id, spec }) => {
    const { company_codes: codes, company_names: names, years } = spec;
    const text = norm([
      id,
      ...codes,
      ...codes.map(code => names?.[code] ?? ""),
      ...years,
    ].join(" "));

    return terms.every(term => text.includes(term));
  });
}
