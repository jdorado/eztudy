// Opens the app from cache at once, then updates it behind the screen.
// The API (another origin) is never cached here: a stale learning space would be worse than a slow one.
const SHELL = 'shell-v1'
const ASSETS = 'assets-v1'
const FONTS = 'fonts-v1'
const KEEP_ASSETS = 80

self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', event => event.waitUntil(
  caches.keys()
    .then(keys => Promise.all(keys.filter(key => ![SHELL, ASSETS, FONTS].includes(key)).map(key => caches.delete(key))))
    .then(() => self.clients.claim()),
))

async function staleWhileRevalidate(request, cacheName) {
  const cache = await caches.open(cacheName)
  const hit = await cache.match(request)
  const fresh = fetch(request).then(response => {
    if (response.ok || response.type === 'opaque') cache.put(request, response.clone())
    return response
  }).catch(() => hit)
  return hit || fresh
}

async function cacheFirst(request) {
  const cache = await caches.open(ASSETS)
  const hit = await cache.match(request)
  if (hit) return hit
  const response = await fetch(request)
  if (response.ok) {
    await cache.put(request, response.clone())
    const keys = await cache.keys()
    await Promise.all(keys.slice(0, Math.max(0, keys.length - KEEP_ASSETS)).map(key => cache.delete(key)))
  }
  return response
}

self.addEventListener('fetch', event => {
  const request = event.request
  if (request.method !== 'GET') return
  const url = new URL(request.url)
  if (url.origin === location.origin) {
    if (request.mode === 'navigate' && url.pathname === '/') event.respondWith(staleWhileRevalidate(new Request('/'), SHELL))
    else if (url.pathname.startsWith('/assets/')) event.respondWith(cacheFirst(request))
  } else if (url.hostname === 'fonts.googleapis.com' || url.hostname === 'fonts.gstatic.com') {
    event.respondWith(staleWhileRevalidate(request, FONTS))
  }
})
