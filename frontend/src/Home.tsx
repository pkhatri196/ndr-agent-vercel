import { useState } from 'react'
import { api, LANGS, REASONS } from './api'
import { navigate } from './App'

export default function Home() {
  const [reason, setReason] = useState('CUSTOMER_NOT_REACHABLE')
  const [lang, setLang] = useState('hinglish')
  const [name, setName] = useState('Priya Sharma')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const start = async () => {
    setBusy(true)
    setErr('')
    try {
      const c = await api.demo(reason, lang, name)
      navigate(`/chat/${c.conversation_id}`)
    } catch (e) {
      setErr(String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="home">
      <div className="home-card">
        <div className="brand-mark">D</div>
        <h1>Dellivery NDR Rescue</h1>
        <p className="muted">
          An AI agent that reaches customers after a failed cash-on-delivery attempt, in their language, fixes the problem, and writes the
          result back to the TMS.
        </p>
        <div className="home-actions">
          <button className="btn primary" onClick={() => navigate('/ops')}>
            Open ops console →
          </button>
        </div>
        <hr />
        <h2>Try it as a customer</h2>
        <p className="muted small">Creates a fresh NDR in the TMS sandbox and opens the customer's chat.</p>
        <div className="form-row">
          <label>
            Failure reason
            <select value={reason} onChange={(e) => setReason(e.target.value)}>
              {Object.entries(REASONS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          </label>
          <label>
            Language
            <select value={lang} onChange={(e) => setLang(e.target.value)}>
              {Object.entries(LANGS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          </label>
          <label>
            Customer name
            <input value={name} onChange={(e) => setName(e.target.value)} />
          </label>
        </div>
        <button className="btn" disabled={busy} onClick={start}>
          {busy ? 'Creating…' : 'Start demo chat'}
        </button>
        {err && <p className="error">{err}</p>}

      </div>
    </div>
  )
}
