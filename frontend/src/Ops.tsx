import { useCallback, useEffect, useRef, useState } from 'react'
import { api, clock, LANGS, REASONS, timeAgo, type ConvDetail, type ConvRow, type Metrics, type PollStatus } from './api'

const STATUSES = ['active', 'resolved', 'handed_off', 'pending_write', 'closed', 'opted_out']
const STATUS_LABEL: Record<string, string> = {
  active: 'Active',
  resolved: 'Resolved',
  handed_off: 'Needs ops',
  pending_write: 'Write pending',
  closed: 'Closed',
  opted_out: 'Opted out',
}

function outcomeLabel(o: Record<string, unknown>): string {
  const t = o?.type as string | undefined
  if (!t) return '—'
  if (t === 'reattempt') return `Re-attempt ${o.date ?? ''} ${o.slot ?? ''}`
  if (t === 'address_update') return `Address → ${o.pincode ?? ''}`
  if (t === 'prepaid') return 'Switched to prepaid'
  if (t === 'rto') return 'RTO confirmed'
  if (t === 'opt_out') return 'Opted out'
  if (t === 'closed_abusive') return 'Closed (abusive)'
  if (t === 'no_reply') return 'No reply'
  if (t === 'pending_write') return `Pending TMS write (${o.action})`
  return t
}

export default function Ops() {
  const [filters, setFilters] = useState({ status: '', reason: '', language: '', brand: '', needs_human: '', q: '' })
  const [rows, setRows] = useState<ConvRow[]>([])
  const [brands, setBrands] = useState<string[]>([])
  const [metrics, setMetrics] = useState<Metrics | null>(null)
  const [selected, setSelected] = useState<string | null>(() => new URLSearchParams(window.location.search).get('chat'))
  const [err, setErr] = useState('')
  const [agent, setAgent] = useState(() => localStorage.getItem('opsAgent') || 'Fatima')
  const [token, setToken] = useState(() => localStorage.getItem('opsToken') || '')
  const [syncMsg, setSyncMsg] = useState('')
  const [poll, setPoll] = useState<PollStatus | null>(null)

  const load = useCallback(async () => {
    try {
      const [l, m, st] = await Promise.all([api.list(filters), api.metrics(), api.status()])
      setPoll(st)
      setRows(l.items)
      setBrands(l.brands)
      setMetrics(m)
      setErr('')
    } catch (e) {
      setErr(String(e))
    }
  }, [filters])

  useEffect(() => {
    load()
    const t = setInterval(load, 4000)
    return () => clearInterval(t)
  }, [load])

  // The open chat lives in the URL (?chat=<id>), so a reload or a shared link reopens it.
  // Phones: list and conversation are separate screens; the phone's back button returns to the list.
  const isNarrow = () => window.matchMedia('(max-width: 820px)').matches
  const urlFor = (id: string | null) => {
    const q = new URLSearchParams(window.location.search)
    if (id) q.set('chat', id)
    else q.delete('chat')
    const s = q.toString()
    return window.location.pathname + (s ? `?${s}` : '')
  }
  const open = (id: string) => {
    if (isNarrow() && !selected) window.history.pushState({ chat: id }, '', urlFor(id)) // back button -> list
    else window.history.replaceState({ chat: id }, '', urlFor(id))
    setSelected(id)
  }
  const back = () => {
    if ((window.history.state as { chat?: string } | null)?.chat && isNarrow()) window.history.back()
    else {
      window.history.replaceState({}, '', urlFor(null))
      setSelected(null)
    }
  }
  useEffect(() => {
    const on = () => setSelected(new URLSearchParams(window.location.search).get('chat'))
    window.addEventListener('popstate', on)
    return () => window.removeEventListener('popstate', on)
  }, [])

  const set = (k: keyof typeof filters) => (e: { target: { value: string } }) => setFilters((f) => ({ ...f, [k]: e.target.value }))

  const sync = async () => {
    setSyncMsg('Polling TMS…')
    try {
      const r = await api.sync()
      setSyncMsg(`Read ${r.seen} NDRs, opened ${r.started} new chats`)
      load()
    } catch (e) {
      setSyncMsg(String(e))
    }
  }

  const simulate = async () => {
    setSyncMsg('Creating a new failed delivery…')
    try {
      const r = await api.simulateNdr()
      setSyncMsg(`New NDR ${r.awb}: chat opened, link sent automatically`)
      await load()
      open(r.conversation_id)
    } catch (e) {
      setSyncMsg(String(e))
    }
  }

  return (
    <div className={`ops ${selected ? 'has-sel' : ''}`}>
      <header className="ops-top">
        <div className="ops-brand">
          <span className="brand-mark sm">D</span> NDR desk
        </div>
        <div className="ops-top-right">
          <PollBadge s={poll} />
          <button className="btn ghost sm" onClick={sync}>
            Poll TMS now
          </button>
          <button className="btn ghost sm" onClick={simulate} title="Creates a new failed delivery in the TMS sandbox and handles it like a polled one: chat opened, link sent automatically.">
            + Simulate new NDR
          </button>
          {syncMsg && <span className="muted small">{syncMsg}</span>}
          <label className="small muted">
            You:{' '}
            <input
              className="inline"
              value={agent}
              onChange={(e) => {
                setAgent(e.target.value)
                localStorage.setItem('opsAgent', e.target.value)
              }}
            />
          </label>
          <label className="small muted">
            Ops token:{' '}
            <input
              className="inline"
              type="password"
              value={token}
              placeholder="(if set)"
              onChange={(e) => {
                setToken(e.target.value)
                localStorage.setItem('opsToken', e.target.value)
              }}
            />
          </label>
        </div>
      </header>

      {metrics && <MetricsBar m={metrics} />}
      {err && <div className="error banner">{err}</div>}

      <div className="ops-main">
        <section className="ops-list">
          <div className="filters">
            <input placeholder="Search AWB, name, brand" value={filters.q} onChange={set('q')} />
            <select value={filters.status} onChange={set('status')}>
              <option value="">All statuses</option>
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {STATUS_LABEL[s]}
                </option>
              ))}
            </select>
            <select value={filters.reason} onChange={set('reason')}>
              <option value="">All reasons</option>
              {Object.entries(REASONS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
            <select value={filters.language} onChange={set('language')}>
              <option value="">All languages</option>
              {Object.entries(LANGS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
            <select value={filters.brand} onChange={set('brand')}>
              <option value="">All brands</option>
              {brands.map((b) => (
                <option key={b}>{b}</option>
              ))}
            </select>
            <select value={filters.needs_human} onChange={set('needs_human')}>
              <option value="">Any</option>
              <option value="true">Needs a human</option>
              <option value="false">Agent handling</option>
            </select>
          </div>
          <div className="rows">
            {rows.length === 0 && <div className="empty">No conversations yet. Use “Poll TMS now” or start a demo chat from the home page.</div>}
            {rows.map((r) => (
              <button key={r.id} className={`row ${selected === r.id ? 'sel' : ''}`} onClick={() => open(r.id)}>
                <div className="row-top">
                  <span className="row-name">
                    {r.customer || r.awb}
                  </span>
                  <span className={`pill s-${r.status}`}>{STATUS_LABEL[r.status] ?? r.status}</span>
                </div>
                <div className="row-meta">
                  <span>{r.awb}</span>·<span>{r.brand}</span>·<span>{REASONS[r.reason_code] ?? r.reason_code}</span>·<span>{LANGS[r.language] ?? r.language}</span>
                </div>
                <div className="row-last">
                  {r.link === 'opened' && <span className="tag ok">Opened</span>}
                  {r.link === 'sent' && <span className="tag">Link sent</span>}
                  {r.human_mode && <span className="tag human">Human</span>}
                  {r.needs_human && !r.human_mode && <span className="tag warn">Needs ops</span>}
                  {r.flags?.includes('abusive') && <span className="tag bad">Abusive</span>}
                  <span className="muted">{r.last_message ? `${r.last_message.role === 'customer' ? '👤 ' : ''}${r.last_message.text}` : ''}</span>
                </div>
                <div className="row-foot muted small">
                  {outcomeLabel(r.outcome)} · {timeAgo(r.created_at)}
                </div>
              </button>
            ))}
          </div>
        </section>
        <section className="ops-detail">{selected ? <Detail id={selected} agent={agent} onChange={load} onBack={back} /> : <div className="empty">Select a conversation</div>}</section>
      </div>
    </div>
  )
}

const SOURCE_LABEL: Record<string, string> = { manual: 'button', scheduler: 'scheduler', 'vercel-cron': 'Vercel cron' }

/** Shows when the TMS was last polled and whether an automatic scheduler is actually calling us. */
function PollBadge({ s }: { s: PollStatus | null }) {
  if (!s) return null
  const p = s.last_poll
  let cls = 'poll-badge'
  let text: string
  if (!s.tms_key_configured) {
    cls += ' bad'
    text = 'TMS_API_KEY not set: polling disabled'
  } else if (!p) {
    cls += ' warn'
    text = 'TMS never polled'
  } else {
    const ageMin = (Date.now() - new Date(p.at.endsWith('Z') || p.at.includes('+') ? p.at : p.at + 'Z').getTime()) / 60000
    if (!p.ok) cls += ' bad'
    else if (ageMin > 10) cls += ' warn'
    else cls += ' ok'
    text = `Last TMS poll: ${timeAgo(p.at)} via ${SOURCE_LABEL[p.source] ?? p.source}${p.ok ? ` · ${p.started ?? 0} new` : ' · failed'}`
  }
  const sched = s.scheduler_running
    ? 'Automatic scheduler is running (called in the last 5 min).'
    : s.last_tick && s.last_tick.source !== 'manual'
      ? `Automatic scheduler last ran ${timeAgo(s.last_tick.at)} (${SOURCE_LABEL[s.last_tick.source] ?? s.last_tick.source}). Not running every minute.`
      : 'No automatic scheduler has called /api/cron/tick yet. New NDRs arrive only when someone clicks "Poll TMS now".'
  const title = [p?.error ? `Error: ${p.error}` : '', sched].filter(Boolean).join('\n')
  return (
    <span className={cls} title={title}>
      <span className="dot" />
      {text}
      {!s.scheduler_running && s.tms_key_configured && <span className="sched-off"> · scheduler off</span>}
    </span>
  )
}

function MetricsBar({ m }: { m: Metrics }) {
  const tiles: [string, string, string?][] = [
    ['Contacted', String(m.contacted), `${m.replied} replied`],
    ['Resolved', String(m.resolved), `${m.rto_confirmed} RTO confirmed`],
    ['Rescued', `${m.rescued_pct}%`, `${m.rescued} shipments`],
    ['Median time to resolve', m.median_minutes_to_resolve == null ? '—' : `${m.median_minutes_to_resolve} min`, 'target < 120 min'],
    ['Needs ops', String(m.needs_human), `${m.human_mode} taken over`],
    ['Cost / rescued', m.cost_per_rescued_inr == null ? '—' : `₹${m.cost_per_rescued_inr}`, `≈ ₹${m.rto_cost_avoided_inr.toLocaleString('en-IN')} RTO avoided`],
    ['Opted out', String(m.opted_out), `${m.abusive_closed} closed (abuse)`],
    ['Link opened', `${m.links_opened_pct}%`, `${m.links_opened} of ${m.links_sent} links`],
  ]
  return (
    <div className="metrics">
      {tiles.map(([k, v, sub]) => (
        <div className="tile" key={k}>
          <div className="tile-k">{k}</div>
          <div className="tile-v">{v}</div>
          {sub && <div className="tile-sub">{sub}</div>}
        </div>
      ))}
    </div>
  )
}

const KIND_LABEL: Record<string, string> = { chat_link: 'Chat link', reminder: 'Reminder' }
const PROVIDER_LABEL: Record<string, string> = { simulated: 'simulated SMS' }

function AutoSent({ share }: { share: ConvDetail['share'] }) {
  if (share.auto.length === 0) return null
  return (
    <div className="auto-sent">
      {share.auto.map((n) => {
        const via = PROVIDER_LABEL[n.provider] ?? n.provider
        const line =
          n.status === 'sent'
            ? `✓ ${KIND_LABEL[n.kind] ?? n.kind} sent automatically to ${n.to} via ${via} · ${timeAgo(n.sent_at!)}`
            : n.status === 'scheduled'
              ? `⏰ ${KIND_LABEL[n.kind] ?? n.kind} queued for ${clock(n.scheduled_for!)} (quiet hours 9 PM–9 AM)`
              : n.status === 'failed'
                ? `⚠ ${KIND_LABEL[n.kind] ?? n.kind} failed (${n.error}); retrying automatically`
                : `– ${KIND_LABEL[n.kind] ?? n.kind} not sent: ${n.error}`
        return (
          <details key={n.kind} className={`auto-line a-${n.status}`}>
            <summary>{line}</summary>
            <div className="auto-text">“{n.text}”</div>
            {n.provider === 'simulated' && <div className="muted small">Simulated: no SMS/WhatsApp provider is configured, so this was recorded but not delivered to a real phone.</div>}
          </details>
        )
      })}
    </div>
  )
}

function ShareBar({ id, share, agent, act }: { id: string; share: ConvDetail['share']; agent: string; act: (fn: () => Promise<unknown>) => Promise<void> }) {
  const [to, setTo] = useState('')
  const [copied, setCopied] = useState(false)
  const digits = (to.replace(/\D/g, '').length === 10 ? '91' : '') + to.replace(/\D/g, '')
  const number = to.trim() ? digits : share.phone
  const msg = encodeURIComponent(share.text)
  const waUrl = `https://wa.me/${number}?text=${msg}`
  const smsUrl = `sms:${number ? '+' + number : ''}?body=${msg}`
  const log = (via: string) => act(() => api.logShare(id, via, to, agent))
  const status = share.opened_at
    ? `Customer opened the link ${timeAgo(share.opened_at)}`
    : share.shared_at
      ? `Link sent ${timeAgo(share.shared_at)}, not opened yet`
      : share.auto.some((n) => n.status === 'scheduled')
        ? 'Link queued until 9 AM (quiet hours)'
        : 'Link not sent yet'
  return (
    <div className="share-bar">
      <div className="share-head">
        <span className="share-tag">Chat link</span>
        <span className={`small ${share.opened_at ? 'opened' : 'muted'}`}>{status}</span>
        <a className="btn sm" href={share.link} target="_blank" rel="noreferrer" title="Opens the customer's chat page in a new tab, exactly what the customer sees when they tap the link.">
          Open link as customer ↗
        </a>
      </div>
      <AutoSent share={share} />
      {share.allowed ? (
        <details className="manual">
          <summary className="small muted">Send it yourself instead (WhatsApp / SMS / copy)</summary>
          <div className="manual-row">
            <input value={to} onChange={(e) => setTo(e.target.value)} placeholder={`Customer's number (default ••••••${share.phone.slice(-4)})`} />
            <a className="btn sm" href={waUrl} target="_blank" rel="noreferrer" onClick={() => log('whatsapp')} title="Opens WhatsApp / WhatsApp Web with the message ready. You press Send.">
              Send on WhatsApp
            </a>
            <a className="btn sm" href={smsUrl} onClick={() => log('sms')} title="Opens your phone's SMS app with the message ready (does nothing on a computer without an SMS app). You press Send.">
              SMS (on phone)
            </a>
            <button
              className="btn ghost sm"
              onClick={async () => {
                await navigator.clipboard.writeText(share.text)
                setCopied(true)
                setTimeout(() => setCopied(false), 1500)
                log('copy')
              }}
            >
              {copied ? 'Copied ✓' : 'Copy message'}
            </button>
          </div>
        </details>
      ) : (
        <div className="muted small">No more messages: the conversation is closed or the customer opted out.</div>
      )}
    </div>
  )
}

function Detail({ id, agent, onChange, onBack }: { id: string; agent: string; onChange: () => void; onBack: () => void }) {
  const [d, setD] = useState<ConvDetail | null>(null)
  const [tab, setTab] = useState<'chat' | 'timeline' | 'tms'>('chat')
  const [text, setText] = useState('')
  const [err, setErr] = useState('')
  const bottom = useRef<HTMLDivElement>(null)

  const load = useCallback(
    async (withTms = false) => {
      try {
        setD(await api.detail(id, withTms))
        setErr('')
      } catch (e) {
        setErr(String(e))
      }
    },
    [id],
  )

  useEffect(() => {
    setD(null)
    load()
    const t = setInterval(() => load(), 3000)
    return () => clearInterval(t)
  }, [load])
  useEffect(() => bottom.current?.scrollIntoView(), [d?.messages.length, tab])

  if (!d)
    return err ? (
      <div className="empty">
        {err.startsWith('404') ? 'This conversation no longer exists.' : err}
        <div style={{ marginTop: 10 }}>
          <button className="btn sm" onClick={onBack}>
            ← Back to chats
          </button>
        </div>
      </div>
    ) : (
      <div className="empty">Loading…</div>
    )
  const c = d.conversation
  const act = async (fn: () => Promise<unknown>) => {
    try {
      await fn()
      setErr('')
      await load()
      onChange()
    } catch (e) {
      setErr(String(e))
    }
  }

  return (
    <div className="detail">
      <button className="back-btn" onClick={onBack}>
        ← Chats
      </button>
      <div className="detail-head">
        <div>
          <h3>
            {c.customer} <span className="muted small">{c.phone}</span>
          </h3>
          <div className="muted small">
            {c.awb} · {c.brand} · {REASONS[c.reason_code]} · {LANGS[c.language]} · {c.city} · started {timeAgo(c.created_at)}
          </div>
          {d.shipment && (
            <div className="muted small">
              Courier remark: “{String(d.shipment.courier_remark)}” · attempt {String(d.shipment.attempt_no)} · COD ₹{String(d.shipment.cod_amount)}
            </div>
          )}
        </div>
        <div className="detail-actions">
          <span className={`pill s-${c.status}`}>{STATUS_LABEL[c.status] ?? c.status}</span>
          {c.human_mode ? (
            <button className="btn sm" onClick={() => act(() => api.release(id, agent))}>
              Hand back to agent
            </button>
          ) : (
            <button className="btn primary sm" disabled={c.status === 'opted_out'} onClick={() => act(() => api.takeover(id, agent))}>
              Take over
            </button>
          )}
          {c.needs_human && (
            <button className="btn ghost sm" onClick={() => act(() => api.markHandled(id))}>
              Mark handled
            </button>
          )}
        </div>
      </div>
      <ShareBar id={id} share={d.share} agent={agent} act={act} />
      <div className="outcome-bar">
        <b>Outcome:</b> {outcomeLabel(c.outcome)}
        {Object.keys(d.pending || {}).length > 0 && <span className="muted"> · awaiting customer “yes” for {String((d.pending as { type?: string }).type)}</span>}
      </div>
      <div className="tabs">
        {(['chat', 'timeline', 'tms'] as const).map((t) => (
          <button
            key={t}
            className={tab === t ? 'on' : ''}
            onClick={() => {
              setTab(t)
              if (t === 'tms') load(true)
            }}
          >
            {t === 'chat' ? 'Conversation' : t === 'timeline' ? `Timeline (${d.timeline.length})` : 'TMS writes'}
          </button>
        ))}
      </div>

      {tab === 'chat' && (
        <div className="thread">
          {d.messages.map((m) => (
            <div key={m.id} className={`bubble ${m.role}`}>
              <div className="bubble-role">{m.role === 'agent' ? 'AI agent' : m.role === 'ops' ? 'Ops' : 'Customer'}</div>
              <div>{m.text}</div>
              <div className="bubble-time">{clock(m.at)}</div>
            </div>
          ))}
          <div ref={bottom} />
        </div>
      )}
      {tab === 'timeline' && (
        <ol className="timeline">
          {d.timeline.map((e) => (
            <li key={e.id} className={`ev ev-${e.type}`}>
              <span className="ev-time">{clock(e.at)}</span>
              <span className="ev-type">{e.type.replaceAll('_', ' ')}</span>
              <span className="ev-detail">
                {Object.entries(e.detail)
                  .filter(([k]) => k !== 'text')
                  .map(([k, v]) => `${k}: ${typeof v === 'object' ? JSON.stringify(v) : String(v)}`)
                  .join(' · ') || (e.detail.text as string) || ''}
                {e.detail.text ? <em> “{String(e.detail.text)}”</em> : null}
              </span>
            </li>
          ))}
        </ol>
      )}
      {tab === 'tms' && (
        <div className="tms">
          <table>
            <thead>
              <tr>
                <th>Action</th>
                <th>Payload</th>
                <th>Status</th>
                <th>Attempts</th>
                <th>Idempotency key</th>
              </tr>
            </thead>
            <tbody>
              {d.tms_writes.length === 0 && (
                <tr>
                  <td colSpan={5} className="muted">
                    No writes yet
                  </td>
                </tr>
              )}
              {d.tms_writes.map((w) => (
                <tr key={w.idempotency_key}>
                  <td>{w.action}</td>
                  <td>
                    <code>{JSON.stringify(w.payload)}</code>
                  </td>
                  <td>
                    <span className={`pill w-${w.status}`}>{w.status}</span>
                    {w.error && <div className="muted small">{w.error}</div>}
                  </td>
                  <td>{w.attempts}</td>
                  <td>
                    <code className="small">{w.idempotency_key.slice(0, 18)}…</code>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <h4>Live TMS shipment</h4>
          {d.tms_shipment ? (
            <>
              <p className="small">
                Status <b>{d.tms_shipment.status}</b> · next attempt <code>{JSON.stringify(d.tms_shipment.next_attempt)}</code>
              </p>
              <ol className="timeline">
                {d.tms_shipment.timeline.map((e, i) => (
                  <li key={i}>
                    <span className="ev-time">{clock(e.at)}</span>
                    <span className="ev-type">{e.event}</span>
                    <span className="ev-detail">{e.detail}</span>
                  </li>
                ))}
              </ol>
            </>
          ) : (
            <p className="muted small">{d.tms_shipment_error ?? 'Loading from TMS…'}</p>
          )}
        </div>
      )}

      {tab === 'chat' && (
        <div className="composer">
          {c.status === 'opted_out' ? (
            <div className="muted small">Customer opted out: messaging is blocked.</div>
          ) : (
            <>
              <input
                value={text}
                placeholder={c.human_mode ? 'Reply as ops…' : 'Typing here takes the conversation over from the agent'}
                onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && text.trim()) {
                    const t = text
                    setText('')
                    act(() => api.opsSend(id, t, agent))
                  }
                }}
              />
              <button
                className="btn primary sm"
                disabled={!text.trim()}
                onClick={() => {
                  const t = text
                  setText('')
                  act(() => api.opsSend(id, t, agent))
                }}
              >
                Send
              </button>
            </>
          )}
        </div>
      )}
      {err && <div className="error">{err}</div>}
    </div>
  )
}
