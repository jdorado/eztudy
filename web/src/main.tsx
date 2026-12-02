import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { deviceAccount } from './api'

const root = createRoot(document.getElementById('app')!)

if ('serviceWorker' in navigator && import.meta.env.PROD) {
  window.addEventListener('load', () => { void navigator.serviceWorker.register('/sw.js').catch(() => undefined) })
}

// This standalone game has transient local profiles and downloadable saves.
// Keep it separate from the authenticated app and canonical learner records.
if (window.location.pathname.replace(/\/$/, '') === '/games/makeover-maths') {
  void import('./games/makeover/MakeoverMaths').then(({ MakeoverMaths }) => {
    root.render(<StrictMode><MakeoverMaths /></StrictMode>)
  })
} else {
  // A device that signed in before opens on the API's own cookie, with no sign-in SDK; any other loads Privy.
  void deviceAccount().then(async account => {
    if (account) {
      const { DeviceApp } = await import('./DeviceApp')
      root.render(<StrictMode><DeviceApp accountId={account.id} /></StrictMode>)
      return
    }
    const appId = import.meta.env.VITE_PRIVY_APP_ID?.trim()
    if (!appId) throw new Error('Configure VITE_PRIVY_APP_ID in web/.env.local.')
    const [{ PrivyProvider }, { App }] = await Promise.all([import('@privy-io/react-auth'), import('./App'), import('./style.css')])
    root.render(
      <StrictMode>
        <PrivyProvider appId={appId} config={{
          loginMethods: ['google'],
          appearance: { theme: 'light', accentColor: '#234cdd' },
          externalWallets: { disableAllExternalWallets: true, walletConnect: { enabled: false } },
          embeddedWallets: {
            ethereum: { createOnLogin: 'off' }, solana: { createOnLogin: 'off' }, showWalletUIs: false,
          },
        }}><App /></PrivyProvider>
      </StrictMode>,
    )
  })
}
