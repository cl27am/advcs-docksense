// Thin wrappers around the FastAPI backend. Events and feedback are only sent with consent.

const DEVICE_KEY = 'docksense.device_id'
const CONSENT_KEY = 'docksense.consent'

export function deviceId() {
  let id = localStorage.getItem(DEVICE_KEY)
  if (!id) {
    id = crypto.randomUUID()
    localStorage.setItem(DEVICE_KEY, id)
  }
  return id
}

export const consent = {
  get: () => localStorage.getItem(CONSENT_KEY), // 'yes' | 'no' | null (not asked yet)
  set: (v) => localStorage.setItem(CONSENT_KEY, v),
}

const shares = () => consent.get() === 'yes'

export async function getRecommendation({ path, from, to }) {
  const q = new URLSearchParams({ path, from_lat: from.lat, from_lon: from.lon })
  if (to) { q.set('to_lat', to.lat); q.set('to_lon', to.lon) }
  if (shares()) q.set('device_id', deviceId())
  const r = await fetch(`/api/recommend?${q}`)
  if (!r.ok) throw new Error(await r.text())
  return r.json()
}

export function logEvent(type, path, payload = {}) {
  if (!shares()) return
  fetch('/api/events', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ device_id: deviceId(), type, path, payload }),
    keepalive: true,
  }).catch(() => {})
}

export function sendFeedback(body) {
  if (!shares()) return Promise.resolve()
  return fetch('/api/feedback', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ device_id: deviceId(), ...body }),
  })
}
