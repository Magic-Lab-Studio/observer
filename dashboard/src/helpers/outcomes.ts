// How a turn ended (agent contract observer.agent.v1): labels, tones and the "why" lines the
// trace page shows. Pure functions; the Spanish text is the i18n key.

export const OUTCOMES = ['answered', 'degraded', 'abstained', 'clarification', 'refused', 'failed', 'cancelled', 'unknown'] as const;
export type Outcome = (typeof OUTCOMES)[number];

export const OUTCOME_LABEL: Record<string, string> = {
  answered: 'Respondido',
  degraded: 'Degradado',
  abstained: 'Abstenido',
  clarification: 'Pidió aclaración',
  refused: 'Rechazado',
  failed: 'Fallido',
  cancelled: 'Cancelado',
  unknown: 'Sin resultado conocido',
};

export const SOURCE_LABEL: Record<string, string> = {
  attribute: 'declarado por el agente',
  close: 'paso de cierre',
  status: 'la traza terminó en error',
  flags: 'respuesta degradada o cortada',
  evidence: 'el modelo terminó su respuesta',
  none: 'sin evidencia',
};

export type Tone = 'good' | 'warn' | 'bad' | 'neutral';

export function outcomeTone(outcome: string | null | undefined): Tone {
  if (outcome === 'answered') return 'good';
  if (outcome === 'failed') return 'bad';
  if (outcome === 'degraded' || outcome === 'abstained' || outcome === 'clarification' || outcome === 'refused') return 'warn';
  return 'neutral';
}

// What happened to the turn's tools (backend app.tool_state): a blocked tool, a permission nobody
// answered and a tool that failed need different fixes, so each has its own label.
export const TOOL_STATE_LABEL: Record<string, string> = {
  blocked: 'Herramienta bloqueada',
  permission_unanswered: 'Permiso sin respuesta',
  permission_denied: 'Permiso denegado',
  executor_error: 'Falló la herramienta',
  ran: 'Herramienta ejecutada',
};

export function toolStateTone(state: string | null | undefined): Tone {
  if (state === 'ran') return 'good';
  if (state === 'executor_error') return 'bad';
  if (state === 'blocked' || state === 'permission_unanswered' || state === 'permission_denied') return 'warn';
  return 'neutral';
}

export interface GateInfo { name: string; stage: string; status: string; reason_codes: string[] }
export interface OutcomeInfo {
  outcome?: string; outcome_source?: string; outcome_reason?: string;
  abstained_with_evidence?: boolean; retrieval_passages?: number; gates?: GateInfo[];
  tool_state?: string; permission?: string; blocked_reasons?: string[];
  tool_calls?: { ok: number; error: number };
}

/** The tool line of the why panel, or null when the turn used no tool. */
export function toolLine(info: OutcomeInfo | null | undefined): WhyLine | null {
  const state = info?.tool_state;
  if (!state || !TOOL_STATE_LABEL[state]) return null;
  const parts: string[] = [...(info?.blocked_reasons ?? [])];
  const calls = info?.tool_calls;
  if (calls && (calls.ok || calls.error)) parts.push(`ok ${calls.ok} · error ${calls.error}`);
  // The detail is codes, shown as they are in any language (like the gate's reason codes).
  const permission = info?.permission;
  if (permission && permission !== 'none' && !state.startsWith('permission_')) parts.push(`permission ${permission}`);
  return { key: 'tool', label: TOOL_STATE_LABEL[state], detail: parts.join(' · '), tone: toolStateTone(state) };
}

export interface WhyLine { key: string; label: string; detail: string; tone: Tone }

/** The lines of the "why" panel, in reading order; empty when the trace has no outcome data. */
export function whyLines(info: OutcomeInfo | null | undefined): WhyLine[] {
  if (!info?.outcome) return [];
  const lines: WhyLine[] = [{
    key: 'outcome',
    label: OUTCOME_LABEL[info.outcome] ?? info.outcome,
    detail: SOURCE_LABEL[info.outcome_source ?? 'none'] ?? info.outcome_source ?? '',
    tone: outcomeTone(info.outcome),
  }];
  if (info.outcome_reason) lines.push({ key: 'reason', label: 'Razón', detail: info.outcome_reason, tone: 'neutral' });
  const tool = toolLine(info);
  if (tool) lines.push(tool);
  for (const g of info.gates ?? []) {
    if (g.status !== 'stop') continue;
    lines.push({
      key: `gate:${g.name}`,
      label: 'Compuerta que detuvo el turno',
      detail: [g.name, ...(g.reason_codes ?? [])].filter(Boolean).join(' · '),
      tone: 'warn',
    });
  }
  if (info.abstained_with_evidence) {
    lines.push({
      key: 'evidence',
      label: 'Se abstuvo con evidencia',
      detail: String(info.retrieval_passages ?? 0),
      tone: 'warn',
    });
  }
  return lines;
}

/** Outcome rates from an Explore query grouped by outcome: [{outcome, count, share}], largest first. */
export function outcomeShares(rows: { outcome?: unknown; count?: unknown }[]): { outcome: string; count: number; share: number }[] {
  const counts = rows
    .map((r) => ({ outcome: String(r.outcome ?? 'unknown'), count: Number(r.count ?? 0) }))
    .filter((r) => r.count > 0);
  const total = counts.reduce((sum, r) => sum + r.count, 0);
  return counts
    .map((r) => ({ ...r, share: total ? r.count / total : 0 }))
    .sort((a, b) => b.count - a.count || a.outcome.localeCompare(b.outcome));
}
