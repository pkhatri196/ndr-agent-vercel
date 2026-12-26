export type Msg = { id: number; role: 'agent' | 'customer' | 'ops' | 'system'; text: string; at: string }

export type ConvRow = {
  id: string
  awb: string
  brand: string
  reason_code: string
  language: string
  status: string
  channel: string
  needs_human: boolean
  human_mode: boolean
  outcome: Record<string, unknown>
  flags: string[]
  customer: string
  phone: string
  city: string
  created_at: string
  resolved_at: string | null
  reminder_sent: boolean
  link: 'sent' | 'opened' | null
  last_message: { role: string; text: string; at: string } | null
}

export type Metrics = {
  links_sent: number
  links_opened: number
  links_opened_pct: number
  notify_provider: string
  conversations: number
  contacted: number
  replied: number
  resolved: number
  rescued: number
  rescued_pct: number
  rto_confirmed: number
  opted_out: number
  abusive_closed: number
  needs_human: number
  human_mode: number
  median_minutes_to_resolve: number | null
  messages_out: number
  cost_total_inr: number
  cost_per_rescued_inr: number | null
  rto_cost_avoided_inr: number
  by_reason: Record<string, { total: number; rescued: number; rto: number }>
  tms_writes: Record<string, number>
}

export type PollInfo = { at: string; source: string; ok: boolean; seen?: number; started?: number; error?: string }
export type PollStatus = { last_poll: PollInfo | null; last_tick: { at: string; source: string } | null; scheduler_running: boolean; tms_key_configured: boolean }

export type TimelineEvent = { id: number; type: string; detail: Record<string, unknown>; at: string; conversation_id: string | null }

export type ConvDetail = {
  conversation: ConvRow
  slots: Record<string, unknown>
  pending: Record<string, unknown>
  shipment: Record<string, unknown> | null
  messages: Msg[]
  timeline: TimelineEvent[]
  tms_writes: { action: string; status: string; attempts: number; idempotency_key: string; payload: Record<string, unknown>; error: string }[]
  tms_shipment?: { status: string; next_attempt: unknown; timeline: { at: string; event: string; detail: string }[] }
  tms_shipment_error?: string
  share: {
    link: string
    text: string
    phone: string
    allowed: boolean
    shared_at: string | null
    shared_via: string | null
    opened_at: string | null
    auto: { kind: string; status: string; provider: string; to: string; text: string; sent_at: string | null; scheduled_for: string | null; error: string }[]
  }
}

const opsToken = () => localStorage.getItem('opsToken') || ''

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (path.startsWith('/api/ops') && opsToken()) headers['X-Ops-Token'] = opsToken()
  const res = await fetch(path, { ...init, headers: { ...headers, ...(init.headers as Record<string, string>) } })
  if (!res.ok) {
    let detail = res.statusText
    try {
      detail = (await res.json()).detail ?? detail
    } catch {
      /* not JSON */
    }
    throw new Error(`${res.status}: ${detail}`)
  }
  return res.json() as Promise<T>
}

export const api = {
  chat: (id: string, after = 0) =>
    call<{ conversation_id: string; awb: string; brand: string; status: string; language: string; human_mode: boolean; customer_first_name: string; messages: Msg[] }>(
      `/api/chat/${id}?after=${after}`,
    ),
  send: (id: string, text: string) => call<{ messages: { text: string }[]; status: string }>(`/api/chat/${id}/messages`, { method: 'POST', body: JSON.stringify({ text }) }),
  demo: (reason_code: string, language: string, customer_name: string) =>
    call<{ conversation_id: string }>(`/api/chat/demo`, { method: 'POST', body: JSON.stringify({ reason_code, language, customer_name }) }),
  list: (params: Record<string, string>) => {
    const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== ''))
    return call<{ items: ConvRow[]; brands: string[] }>(`/api/ops/conversations?${q}`)
  },
  detail: (id: string, tms = false) => call<ConvDetail>(`/api/ops/conversations/${id}${tms ? '?tms=1' : ''}`),
  metrics: () => call<Metrics>(`/api/ops/metrics`),
  status: () => call<PollStatus>(`/api/ops/status`),
  takeover: (id: string, agent: string) => call(`/api/ops/conversations/${id}/takeover?agent=${encodeURIComponent(agent)}`, { method: 'POST' }),
  release: (id: string, agent: string) => call(`/api/ops/conversations/${id}/release?agent=${encodeURIComponent(agent)}`, { method: 'POST' }),
  opsSend: (id: string, text: string, agent: string) => call(`/api/ops/conversations/${id}/messages`, { method: 'POST', body: JSON.stringify({ text, agent }) }),
  logShare: (id: string, via: string, to: string, agent: string) => call(`/api/ops/conversations/${id}/share`, { method: 'POST', body: JSON.stringify({ via, to: to || null, agent }) }),
  markHandled: (id: string) => call(`/api/ops/conversations/${id}/resolve`, { method: 'POST' }),
  sync: () => call<{ seen: number; started: number }>(`/api/ops/sync?pages=1&max_new=5`, { method: 'POST' }),
  simulateNdr: () => call<{ conversation_id: string; awb: string }>(`/api/ops/simulate-ndr`, { method: 'POST', body: '{}' }),
  tick: () => call<Record<string, unknown>>(`/api/ops/tick`, { method: 'POST' }),
}

export const REASONS: Record<string, string> = {
  CUSTOMER_NOT_REACHABLE: 'Not reachable',
  ADDRESS_ISSUE: 'Address issue',
  FUTURE_DELIVERY_REQUESTED: 'Deliver later',
  CUSTOMER_REFUSED: 'Refused',
  COD_NOT_READY: 'Cash not ready',
}
export const LANGS: Record<string, string> = { en: 'English', hinglish: 'Hinglish', hi: 'हिन्दी', ta: 'தமிழ்' }

export function timeAgo(iso: string): string {
  const s = (Date.now() - new Date(iso.endsWith('Z') || iso.includes('+') ? iso : iso + 'Z').getTime()) / 1000
  if (s < 60) return `${Math.max(0, Math.floor(s))}s ago`
  if (s < 3600) return `${Math.floor(s / 60)}m ago`
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`
  return `${Math.floor(s / 86400)}d ago`
}

export function clock(iso: string): string {
  const d = new Date(iso.endsWith('Z') || iso.includes('+') ? iso : iso + 'Z')
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}
