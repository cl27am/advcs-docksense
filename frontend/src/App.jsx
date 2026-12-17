import { useEffect, useMemo, useState } from 'react'
import MapView from './components/MapView.jsx'
import StationList from './components/StationList.jsx'
import FeedbackSheet from './components/FeedbackSheet.jsx'
import ConsentBanner from './components/ConsentBanner.jsx'
import { useLocation } from './hooks/useLocation.js'
import { useStations } from './hooks/useStations.js'
import { consent, getRecommendation, logEvent, sendFeedback } from './api.js'
import { DEFAULT_CENTER, metersBetween } from './geo.js'

const PATHS = [
  { id: 'bike', label: 'Find a bike' },
  { id: 'dock', label: 'Find a dock' },
  { id: 'plan', label: 'Plan a ride' },
]
const ARRIVED_M = 40

function ago(ts) {
  if (!ts) return ''
  const s = Math.max(0, Math.round(Date.now() / 1000 - ts))
  return s < 90 ? `updated ${s} s ago` : `updated ${Math.round(s / 60)} min ago`
}

export default function App() {
  const [path, setPath] = useState('dock')
  const [phase, setPhase] = useState('search')        // search | results | going | feedback
  const [destination, setDestination] = useState(null)
  const [rec, setRec] = useState(null)
  const [pickup, setPickup] = useState(null)
  const [dropoff, setDropoff] = useState(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const [askConsent, setAskConsent] = useState(consent.get() === null)
  const [, tick] = useState(0)

  const going = phase === 'going'
  const { loc, error: locError } = useLocation({ riding: going })
  const me = loc || null
  const start = me || DEFAULT_CENTER
  const viewCenter = going && dropoff ? dropoff : destination || start
  const { data: live } = useStations(viewCenter, { riding: going })

  // refresh the "updated N s ago" label without refetching anything
  useEffect(() => { const t = setInterval(() => tick((n) => n + 1), 15000); return () => clearInterval(t) }, [])

  const target = path === 'bike' ? pickup : dropoff
  const needsDestination = path !== 'bike'

  const reset = () => { setPhase('search'); setRec(null); setPickup(null); setDropoff(null); setErr(null) }
  const switchPath = (p) => { setPath(p); reset() }

  async function find() {
    setBusy(true); setErr(null)
    try {
      const r = await getRecommendation({ path, from: start, to: needsDestination ? destination : null })
      setRec(r)
      setPickup(r.pickup?.[0] ?? null)
      setDropoff(r.dropoff?.[0] ?? null)
      setPhase('results')
      logEvent('search', path, { from_lat: start.lat, from_lon: start.lon, to_lat: destination?.lat, to_lon: destination?.lon })
    } catch (e) {
      setErr('Could not get suggestions. Is the backend running?')
    } finally {
      setBusy(false)
    }
  }

  function go() {
    for (const s of [pickup, dropoff]) {
      if (s) logEvent('station_chosen', path, { station_id: s.station_id, recommendation_id: rec?.recommendation_id, prediction_id: s.prediction_id })
    }
    setPhase('going')
  }

  // While riding to a dock, re-rank whenever the feed updates so a filling dock is caught early.
  useEffect(() => {
    if (!going || path === 'bike' || !live?.data_updated_at) return
    getRecommendation({ path: 'dock', from: start, to: destination }).then(setRec).catch(() => {})
  }, [live?.data_updated_at]) // eslint-disable-line

  const better = useMemo(() => {
    if (!going || !dropoff || !rec?.dropoff?.length) return null
    const mine = rec.dropoff.find((s) => s.station_id === dropoff.station_id)
    const top = rec.dropoff[0]
    if (top.station_id !== dropoff.station_id && mine && mine.at_arrival.p_dock < 0.5) return top
    return null
  }, [rec, dropoff, going])

  // Arrival: within 40 m of the target station opens the feedback screen.
  useEffect(() => {
    if (going && me && target && metersBetween(me, target) < ARRIVED_M) arrived()
  }, [me, going, target]) // eslint-disable-line

  function arrived() {
    logEvent('arrival', path, { station_id: target?.station_id, recommendation_id: rec?.recommendation_id })
    setPhase('feedback')
  }

  async function submitFeedback(outcome, detail) {
    await sendFeedback({ path, recommendation_id: rec?.recommendation_id, station_id: target?.station_id, outcome, detail })
    reset()
  }

  const highlight = new Set([pickup, dropoff].filter(Boolean).map((s) => s.station_id))
  const canFind = !needsDestination || destination

  return (
    <div className="app">
      <header className="top">
        <h1>DockSense</h1>
        <nav className="tabs">
          {PATHS.map((p) => (
            <button key={p.id} className={p.id === path ? 'active' : ''} onClick={() => switchPath(p.id)} disabled={going}>
              {p.label}
            </button>
          ))}
        </nav>
      </header>

      <MapView
        center={viewCenter}
        me={me}
        stations={live?.stations ?? []}
        count={path === 'bike' ? 'bikes' : 'docks'}
        destination={needsDestination ? destination : null}
        onPickDestination={needsDestination && phase === 'search' ? setDestination : undefined}
        highlight={highlight}
        follow={going}
      />

      <main className="panel">
        <p className="status muted small">
          {locError ? 'Location off: using Midtown as your start.' : me ? '' : 'Finding your location...'}{' '}
          {live && ago(live.data_updated_at)}
        </p>

        {phase === 'search' && (
          <>
            {needsDestination && <p>{destination ? 'Destination set. Tap the map again to move it.' : 'Tap the map to set your destination.'}</p>}
            <button className="primary wide" disabled={!canFind || busy} onClick={find}>
              {busy ? 'Predicting...' : path === 'bike' ? 'Find bikes near me' : path === 'dock' ? 'Find docks near destination' : 'Plan my ride'}
            </button>
          </>
        )}

        {phase === 'results' && rec && (
          <>
            <StationList title="Pick up at" stations={rec.pickup} kind="bike" chosenId={pickup?.station_id} onChoose={setPickup} />
            <StationList title="Drop off at" stations={rec.dropoff} kind="dock" chosenId={dropoff?.station_id} onChoose={setDropoff} />
            <div className="row">
              <button className="primary" onClick={go} disabled={!target}>{path === 'bike' ? 'Walk there' : 'Start ride'}</button>
              <button onClick={reset}>Back</button>
            </div>
          </>
        )}

        {going && (
          <>
            <p>Heading to <strong>{target?.name}</strong>. Feedback opens when you arrive.</p>
            {better && (
              <div className="alert">
                {dropoff.name} is filling up. <button className="link" onClick={() => setDropoff(better)}>Switch to {better.name}</button>
              </div>
            )}
            <div className="row">
              <button className="primary" onClick={arrived}>I'm here</button>
              <button onClick={reset}>Cancel</button>
            </div>
          </>
        )}

        {err && <p className="error">{err}</p>}
        {rec && <p className="muted small">Model: {rec.model_version}</p>}
      </main>

      {phase === 'feedback' && <FeedbackSheet path={path} onSubmit={submitFeedback} onSkip={() => submitFeedback('skipped')} />}
      {askConsent && phase !== 'feedback' && (
        <ConsentBanner onAnswer={(v) => { consent.set(v); setAskConsent(false); logEvent('consent', null, { answer: v }) }} />
      )}
    </div>
  )
}
