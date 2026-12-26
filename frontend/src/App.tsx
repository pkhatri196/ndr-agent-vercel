import { useEffect, useState } from 'react'
import Chat from './Chat'
import Home from './Home'
import Ops from './Ops'

/** Tiny path router: /chat/:id, /ops, / */
export function navigate(path: string) {
  window.history.pushState({}, '', path)
  window.dispatchEvent(new PopStateEvent('popstate'))
}

export default function App() {
  const [path, setPath] = useState(window.location.pathname)
  useEffect(() => {
    const on = () => setPath(window.location.pathname)
    window.addEventListener('popstate', on)
    return () => window.removeEventListener('popstate', on)
  }, [])

  const chat = path.match(/^\/chat\/([\w-]+)/)
  if (chat) return <Chat id={chat[1]} />
  if (path.startsWith('/ops')) return <Ops />
  return <Home />
}
