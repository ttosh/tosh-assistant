import { useState } from 'react'
import { useAuth } from 'react-oidc-context'
import Markdown from 'react-markdown'
import { askAgent } from './agent'

type Exchange = { id: string; question: string; segments: string[]; done: boolean; error?: string }

export default function App() {
  const auth = useAuth()
  const [sessionId] = useState(() => {
    const saved = sessionStorage.getItem('sessionId')
    if (saved) return saved
    const id = crypto.randomUUID()
    sessionStorage.setItem('sessionId', id)
    return id
  })
  const [question, setQuestion] = useState('')
  const [exchanges, setExchanges] = useState<Exchange[]>([])
  const busy = exchanges.some((x) => !x.done)

  function update(id: string, change: (x: Exchange) => Exchange) {
    setExchanges((list) => list.map((x) => (x.id === id ? change(x) : x)))
  }

  async function signOut() {
    await auth.removeUser()
    sessionStorage.removeItem('sessionId')
    const params = new URLSearchParams({ client_id: import.meta.env.VITE_CLIENT_ID, logout_uri: window.location.origin + '/' })
    window.location.href = `https://${import.meta.env.VITE_COGNITO_DOMAIN}/logout?${params}`
  }

  async function ask() {
    const id = crypto.randomUUID()
    const q = question.trim()
    setQuestion('')
    setExchanges((list) => [{ id, question: q, segments: [], done: false }, ...list])
    try {
      await askAgent(auth.user!.access_token, sessionId, q, {
        onMessageStart: () => update(id, (x) => ({ ...x, segments: [...x.segments, ''] })),
        onText: (text) =>
          update(id, (x) => {
            const segments = x.segments.length ? [...x.segments] : ['']
            segments[segments.length - 1] += text
            return { ...x, segments }
          }),
      })
      update(id, (x) => ({ ...x, done: true }))
    } catch (err) {
      update(id, (x) => ({ ...x, done: true, error: (err as Error).message }))
    }
  }

  if (auth.isLoading) return <div className="signin"><p>Loading…</p></div>
  if (auth.error) return <div className="signin"><p className="error">Sign-in error: {auth.error.message}</p></div>
  if (!auth.isAuthenticated) {
    return (
      <div className="signin">
        <h1>Tosh Assistant</h1>
        <button onClick={() => auth.signinRedirect()}>Sign in</button>
      </div>
    )
  }

  return (
    <div className="app">
      <div className="topbar">
        <span>Signed in as {auth.user?.profile['cognito:username'] as string}</span>
        <button className="secondary" onClick={signOut}>Sign out</button>
      </div>

      <form className="ask" onSubmit={(e) => { e.preventDefault(); ask() }}>
        <input value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="Ask about a case…" autoFocus />
        <button disabled={busy || !question.trim()}>{busy ? 'Working…' : 'Ask'}</button>
      </form>

      {exchanges.map((x) => {
        const parts = x.segments.filter(Boolean)
        const status = parts.slice(0, -1)
        const answer = parts.at(-1)
        return (
          <section className="card" key={x.id}>
            <div className="question">{x.question}</div>
            {status.map((s, i) => <div className="status" key={i}>{s}</div>)}
            {!x.done && <div className="status">Working…</div>}
            {x.error && <div className="error">Error: {x.error}</div>}
            {answer && <div className="answer"><Markdown>{answer}</Markdown></div>}
          </section>
        )
      })}
    </div>
  )
}