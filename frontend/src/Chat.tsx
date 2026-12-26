import { useCallback, useEffect, useRef, useState } from 'react'
import { api, clock, type Msg } from './api'

/** WhatsApp-style customer chat. Polls for new messages (works on serverless hosting). */
export default function Chat({ id }: { id: string }) {
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [meta, setMeta] = useState<{ brand: string; awb: string; status: string; human_mode: boolean } | null>(null)
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const [err, setErr] = useState('')
  const lastId = useRef(0)
  const bottom = useRef<HTMLDivElement>(null)

  const poll = useCallback(async () => {
    try {
      const r = await api.chat(id, lastId.current)
      setMeta({ brand: r.brand, awb: r.awb, status: r.status, human_mode: r.human_mode })
      if (r.messages.length) {
        lastId.current = r.messages[r.messages.length - 1].id
        setMsgs((m) => [...m, ...r.messages.filter((x) => !m.some((y) => y.id === x.id))])
      }
      setErr('')
    } catch (e) {
      setErr(String(e))
    }
  }, [id])

  useEffect(() => {
    poll()
    const t = setInterval(poll, 2500)
    return () => clearInterval(t)
  }, [poll])

  useEffect(() => bottom.current?.scrollIntoView({ behavior: 'smooth' }), [msgs.length])

  const send = async () => {
    const t = text.trim()
    if (!t || sending) return
    setSending(true)
    setText('')
    const optimistic: Msg = { id: -Date.now(), role: 'customer', text: t, at: new Date().toISOString() }
    setMsgs((m) => [...m, optimistic])
    try {
      await api.send(id, t)
      setMsgs((m) => m.filter((x) => x.id !== optimistic.id))
      await poll()
    } catch (e) {
      setErr(String(e))
    } finally {
      setSending(false)
    }
  }

  return (
    <div className="wa-shell">
      <div className="wa">
        <header className="wa-header">
          <div className="wa-avatar">D</div>
          <div>
            <div className="wa-title">Dellivery{meta?.brand ? ` · ${meta.brand}` : ''}</div>
            <div className="wa-sub">{meta?.human_mode ? 'Delivery team is typing to you' : 'Delivery assistant · usually replies instantly'}</div>
          </div>
        </header>
        <div className="wa-body">
          <div className="wa-day">Today</div>
          {msgs.map((m) => (
            <div key={m.id} className={`wa-msg ${m.role === 'customer' ? 'out' : 'in'}`}>
              {m.role === 'ops' && <div className="wa-from">Delivery team</div>}
              <div className="wa-text">{m.text}</div>
              <div className="wa-time">
                {clock(m.at)}
                {m.role === 'customer' && <span className="ticks"> ✓✓</span>}
              </div>
            </div>
          ))}
          {meta?.status === 'opted_out' && <div className="wa-note">You have opted out. No more messages will be sent.</div>}
          <div ref={bottom} />
        </div>
        {err && <div className="wa-err">{err}</div>}
        <footer className="wa-input">
          <input
            value={text}
            placeholder="Type a message"
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && send()}
            disabled={meta?.status === 'opted_out'}
          />
          <button onClick={send} disabled={sending || !text.trim()} aria-label="Send">
            ➤
          </button>
        </footer>
      </div>
      <p className="wa-caption">
        Customer view for AWB {meta?.awb}. In production this is delivered over WhatsApp.{' '}
        <a href="/ops" target="_blank">
          Open ops console
        </a>
      </p>
    </div>
  )
}
