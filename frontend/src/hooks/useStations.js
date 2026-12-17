import { useEffect, useRef, useState } from 'react'

// Polls /api/stations near `center`, as cheaply as possible:
// - every 30 s while riding, 60 s while browsing (the Citi Bike feed itself only updates every 60 s)
// - paused while the tab is hidden; one immediate fetch when it comes back
// - sends If-None-Match, so an unchanged feed costs a body-less 304
// - the area key is rounded to ~150 m, so small moves do not trigger a refetch
export function useStations(center, { riding, radius = 800 }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const etag = useRef(null)
  const lat = center ? Math.round(center.lat * 700) / 700 : null
  const lon = center ? Math.round(center.lon * 530) / 530 : null

  useEffect(() => {
    if (lat === null) return
    etag.current = null
    let timer = null
    let cancelled = false
    const url = `/api/stations?lat=${lat}&lon=${lon}&radius_m=${radius}`

    const poll = async () => {
      if (document.hidden) return
      try {
        const r = await fetch(url, { headers: etag.current ? { 'If-None-Match': etag.current } : {} })
        if (r.status === 304 || cancelled) return
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        etag.current = r.headers.get('ETag')
        setData(await r.json())
        setError(null)
      } catch (e) {
        if (!cancelled) setError(e.message)
      }
    }
    const schedule = () => {
      clearInterval(timer)
      timer = setInterval(poll, riding ? 30000 : 60000)
    }
    const onVisibility = () => {
      if (document.hidden) clearInterval(timer)
      else { poll(); schedule() }
    }
    poll()
    schedule()
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      cancelled = true
      clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [lat, lon, radius, riding])

  return { data, error }
}
