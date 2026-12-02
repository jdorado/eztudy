const configuredApiBase = import.meta.env.VITE_API_BASE_URL?.trim().replace(/\/$/, '') ?? ''

export function apiUrl(path: string): string {
  if (!path.startsWith('/api/')) throw new Error('API paths must start with /api/.')
  return configuredApiBase + path
}

/** The device-session routes go through the app's own origin (a rewrite to the API), so Safari keeps their cookie 90 days. */
export function deviceUrl(path: string): string {
  if (!path.startsWith('/api/device/')) throw new Error('Device paths must start with /api/device/.')
  return path
}
