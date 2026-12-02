import { apiUrl, deviceUrl } from './config'
import type { Identity, Session } from './session'

export interface Account {
  id: string
  tenant_id: string
  created_at: string
}

const IDENTITY_KEY = 'eztudy.identity'
const SIGNED_OUT_KEY = 'eztudy.signed-out'

/** Every API call: the session's proof, plus the device cookie. */
export async function apiFetch(session: Session, path: string, init: RequestInit = {}): Promise<Response> {
  const response = await fetch(apiUrl(path), {
    ...init, cache: 'no-store', credentials: 'include',
    headers: { ...(await session.auth()), ...(init.headers as Record<string, string> | undefined) },
  })
  if (response.status === 401) session.expired?.()
  return response
}

export async function ensureAccount(token: string, signal: AbortSignal): Promise<Account> {
  const response = await fetch(apiUrl('/api/account'), {
    method: 'POST', headers: { Authorization: `Bearer ${token}` }, cache: 'no-store', signal,
  })
  if (!response.ok) {
    throw new Error(response.status === 401
      ? 'Please sign out and sign in again.'
      : response.status === 403
        ? 'This Eztudy installation is invite-only.'
        : 'We couldn’t open your learning space. Please try again.')
  }
  return response.json()
}

/** A device that signed in before holds the API's own cookie: this resolves at once, with no sign-in SDK.
 *  A device that never minted one (no saved identity) skips the round trip and goes straight to sign-in. */
export async function deviceAccount(): Promise<Account | null> {
  try {
    if (localStorage.getItem(IDENTITY_KEY) === null) return null
    const response = await fetch(deviceUrl('/api/device/me'), { cache: 'no-store', credentials: 'include' })
    return response.ok ? await response.json() : null
  } catch { return null }
}

/** After a Privy sign-in, ask the API for this device's own 90-day session (best effort: Privy still works without it). */
export async function mintDeviceSession(token: string, identity: Identity): Promise<void> {
  try {
    const response = await fetch(deviceUrl('/api/device/session'), {
      method: 'POST', headers: { Authorization: `Bearer ${token}` }, cache: 'no-store', credentials: 'include',
    })
    if (response.ok) localStorage.setItem(IDENTITY_KEY, JSON.stringify(identity))
  } catch { /* the next open signs in again */ }
}

export async function endDeviceSession(): Promise<void> {
  try { await fetch(deviceUrl('/api/device/session'), { method: 'DELETE', cache: 'no-store', credentials: 'include' }) } catch { /* expires on its own */ }
  try { localStorage.removeItem(IDENTITY_KEY) } catch { /* display only */ }
}

/** Display name and email shown in the profile; never authority. */
export function savedIdentity(): Identity {
  try { return JSON.parse(localStorage.getItem(IDENTITY_KEY) ?? '{}') as Identity } catch { return {} }
}

/** A known device has no Privy session loaded: leave a note so the next sign-in screen also clears Privy's own login. */
export function markSignedOut(): void {
  try { sessionStorage.setItem(SIGNED_OUT_KEY, '1') } catch { /* best effort */ }
}
export function takeSignedOut(): boolean {
  try {
    const flagged = sessionStorage.getItem(SIGNED_OUT_KEY) === '1'
    if (flagged) sessionStorage.removeItem(SIGNED_OUT_KEY)
    return flagged
  } catch { return false }
}
