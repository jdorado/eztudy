import { useEffect, useMemo, useRef, useState } from 'react'
import { usePrivy } from '@privy-io/react-auth'
import { endDeviceSession, ensureAccount, mintDeviceSession, takeSignedOut, type Account } from './api'
import { PublishedSpace } from './PublishedSpace'
import { SessionContext, type Session } from './session'

export function App() {
  const { ready, authenticated, login, logout, getAccessToken, user } = usePrivy()
  const [account, setAccount] = useState<{ subject: string; value: Account } | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const subject = user?.id
  // Signed out on a known device (no Privy loaded then): clear Privy's own login before offering sign-in again.
  const [clearing, setClearing] = useState(takeSignedOut)
  useEffect(() => {
    if (!clearing || !ready) return
    if (authenticated) void logout().finally(() => setClearing(false))
    else setClearing(false)
  }, [clearing, ready, authenticated, logout])
  const identity = useMemo(() => ({name: user?.google?.name ?? undefined, email: user?.google?.email ?? undefined}), [user?.google?.name, user?.google?.email])
  const identityRef = useRef(identity)
  identityRef.current = identity
  const session = useMemo<Session>(() => ({
    auth: async () => {
      const token = await getAccessToken()
      if (!token) throw new Error('Please sign in again.')
      return {Authorization: `Bearer ${token}`}
    },
    identity,
    signOut: () => void endDeviceSession().finally(() => void logout()),
  }), [getAccessToken, identity, logout])

  useEffect(() => {
    setAccount(null)
    setError('')
    if (clearing || !ready || !authenticated || !subject) return
    const controller = new AbortController()
    void (async () => {
      try {
        const token = await getAccessToken()
        if (!token) throw new Error('Please sign out and sign in again.')
        const value = await ensureAccount(token, controller.signal)
        if (!controller.signal.aborted) {
          setAccount({ subject, value })
          void mintDeviceSession(token, identityRef.current)
        }
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : 'Sign-in failed.')
      }
    })()
    return () => controller.abort()
  }, [clearing, ready, authenticated, subject, getAccessToken, attempt])

  const currentAccount = account && account.subject === subject ? account.value : null
  const name = user?.google?.name?.split(' ')[0]
  const isLoading = !ready || clearing || (authenticated && !currentAccount && !error)

  if (authenticated && currentAccount && !clearing) return <SessionContext.Provider value={session}><PublishedSpace key={currentAccount.id} /></SessionContext.Provider>

  return (
    <main className="auth-gate">
      <section className="auth-card" aria-labelledby="auth-title">
        <div className="auth-brand" aria-label="Eztudy"><span>eztudy</span><i aria-hidden="true" /></div>
        <div className="auth-copy">
          <p className="eyebrow">Your learning space</p>
          <h1 id="auth-title">{authenticated ? `Welcome${name ? `, ${name}` : ''}.` : 'Continue your path.'}</h1>
          <p>{authenticated
            ? 'A space for the things you want to understand deeply.'
            : 'One timeline, one Coach, and the work you want to return to.'}</p>
        </div>
        <div className="auth-actions">
          {isLoading ? <p className="status" role="status">Opening your learning space…</p>
            : !authenticated ? <>
              <button className="auth-google-button" onClick={() => login()}>
                <span className="auth-google-mark" aria-hidden="true">G</span>Continue with Google
              </button>
              <p className="auth-footnote">Your programs and conversations are private to your account.</p>
            </> : error ? <>
              <p role="alert" className="error">{error}</p>
              {error.includes('invite-only') && subject && (
                <p className="status-detail">For an invitation, share this account ID with the site owner: <code>{subject}</code></p>
              )}
              <button className="auth-google-button" onClick={() => setAttempt(value => value + 1)}>Try again</button>
            </> : <div className="account-confirmation">
              <span className="confirmation-mark" aria-hidden="true">✓</span>
              <h2>You’re signed in.</h2>
              <p>Your private account is ready. Your learning space starts here.</p>
              <p className="status-detail">Chat and learning content are coming next.</p>
            </div>}
          {authenticated && <button className="sign-out" onClick={() => session.signOut()}>Sign out</button>}
        </div>
      </section>
    </main>
  )
}
