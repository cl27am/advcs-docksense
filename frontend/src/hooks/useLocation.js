import { useEffect, useRef, useState } from 'react'
import { metersBetween } from '../geo.js'

const MIN_MOVE_M = 25 // ignore GPS jitter below this

// Battery-friendly location:
// - watchPosition lets the phone report when it moves, instead of us asking on a timer
// - high accuracy (GPS chip) only while riding; network/Wi-Fi accuracy while browsing
// - stops watching while the tab is hidden, restarts when it is visible again
export function useLocation({ riding }) {
  const [loc, setLoc] = useState(null)
  const [error, setError] = useState(null)
  const last = useRef(null)

  useEffect(() => {
    if (!('geolocation' in navigator)) { setError('This browser has no location support.'); return }
    let watchId = null
    const start = () => {
      if (watchId !== null) return
      watchId = navigator.geolocation.watchPosition(
        (p) => {
          const next = { lat: p.coords.latitude, lon: p.coords.longitude, accuracy: p.coords.accuracy }
          if (last.current && metersBetween(last.current, next) < MIN_MOVE_M) return
          last.current = next
          setLoc(next)
          setError(null)
        },
        (e) => setError(e.message),
        { enableHighAccuracy: riding, maximumAge: riding ? 5000 : 60000, timeout: 20000 },
      )
    }
    const stop = () => {
      if (watchId !== null) navigator.geolocation.clearWatch(watchId)
      watchId = null
    }
    const onVisibility = () => (document.hidden ? stop() : start())
    if (!document.hidden) start()
    document.addEventListener('visibilitychange', onVisibility)
    return () => { stop(); document.removeEventListener('visibilitychange', onVisibility) }
  }, [riding])

  return { loc, error }
}
