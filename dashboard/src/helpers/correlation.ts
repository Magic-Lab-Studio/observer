/** Pure helpers for roadmap step 16: a trace's correlation ids and version keys, and the trace
 * list filtered by one of them (no React imports, so Node can test them). */

export type Pairs = Record<string, string[]>;
export type PairFilter = 'correlation_id' | 'version';

/** Spanish labels (translated with t() where shown); the backend's key set is closed. */
export const PAIR_LABELS: Record<string, string> = {
  job_id: 'Trabajo',
  run_id: 'Ejecución',
  conversation_id: 'Conversación',
  'vcs.commit': 'Commit',
  'vcs.branch': 'Rama',
  'service.version': 'Versión del servicio',
  'observer.build': 'Build del Observer',
};

const ORDER = Object.keys(PAIR_LABELS);
const HEX = /^[0-9a-f]{7,64}$/i;

export interface PairRow {
  key: string;
  label: string;
  value: string;
  /** What the cell shows: a full commit hash is cut to 12 characters (the title keeps it whole). */
  display: string;
}

/** One row per value, keys in the backend's order, unknown keys after them by name. */
export function pairRows(pairs: Pairs | null | undefined): PairRow[] {
  if (!pairs || typeof pairs !== 'object') return [];
  const rank = (k: string) => (ORDER.includes(k) ? ORDER.indexOf(k) : ORDER.length);
  const keys = Object.keys(pairs).sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
  const rows: PairRow[] = [];
  for (const key of keys) {
    const values = Array.isArray(pairs[key]) ? pairs[key] : [];
    for (const value of values) {
      if (typeof value !== 'string' || !value) continue;
      const display = key === 'vcs.commit' && HEX.test(value) && value.length > 12 ? value.slice(0, 12) : value;
      rows.push({ key, label: PAIR_LABELS[key] ?? key, value, display });
    }
  }
  return rows;
}

/** The trace list filtered by one value. */
export function tracesHref(filter: PairFilter, value: string): string {
  return `/traces?${new URLSearchParams({ [filter]: value }).toString()}`;
}

/** The step-16 filters a trace-list URL carries (absent ones are ''). */
export function listFilters(search: string): { correlation_id: string; version: string } {
  const q = new URLSearchParams(search);
  return { correlation_id: q.get('correlation_id')?.trim() ?? '', version: q.get('version')?.trim() ?? '' };
}

/** The URL query for the trace list's filters: empty ones are left out, other params kept. */
export function withListFilters(search: string, filters: { correlation_id: string; version: string }): string {
  const q = new URLSearchParams(search);
  for (const key of ['correlation_id', 'version'] as const) {
    const v = filters[key].trim();
    if (v) q.set(key, v); else q.delete(key);
  }
  return q.toString();
}

/** A short version label for a list row: the commit (7 characters), else the service version,
 * else the branch. The Observer build is left out: every trace has one, so it says nothing. */
export function versionSummary(version: Pairs | null | undefined): string {
  if (!version) return '';
  const first = (k: string) => (Array.isArray(version[k]) ? version[k].find((v) => typeof v === 'string' && v) : undefined);
  const commit = first('vcs.commit');
  if (commit) return HEX.test(commit) ? commit.slice(0, 7) : commit;
  return first('service.version') ?? first('vcs.branch') ?? '';
}
