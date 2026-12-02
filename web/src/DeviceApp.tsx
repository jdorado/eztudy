import { useMemo } from 'react'
import { endDeviceSession, markSignedOut, savedIdentity } from './api'
import { PublishedSpace } from './PublishedSpace'
import { SessionContext, type Session } from './session'
import './style.css'

/** A known device: opens on the API's own cookie, so the sign-in SDK is never loaded. */
export function DeviceApp({ accountId }: { accountId: string }) {
  const session = useMemo<Session>(() => ({
    auth: async () => ({}),
    identity: savedIdentity(),
    signOut: () => void endDeviceSession().finally(() => { markSignedOut(); location.reload() }),
    expired: () => location.reload(),
  }), [])
  return <SessionContext.Provider value={session}><PublishedSpace key={accountId} /></SessionContext.Provider>
}
