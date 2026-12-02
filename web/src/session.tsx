import { createContext, useContext } from 'react'

export interface Identity { name?: string; email?: string }

/** How the app proves who it is: a Privy bearer token, or nothing extra on a known device (the cookie travels itself). */
export interface Session {
  auth: () => Promise<Record<string, string>>
  identity: Identity
  signOut: () => void
  /** A device session that stopped working (expired, revoked): start over from sign-in. */
  expired?: () => void
}

export const SessionContext = createContext<Session | null>(null)

export function useSession(): Session {
  const session = useContext(SessionContext)
  if (!session) throw new Error('Session missing.')
  return session
}
