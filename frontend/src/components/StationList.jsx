function pct(p) { return `${Math.round(p * 100)}%` }

// One card per suggested station. `kind` is 'bike' (pickup) or 'dock' (drop-off).
export default function StationList({ title, stations, kind, chosenId, onChoose }) {
  if (!stations?.length) return null
  return (
    <section className="list">
      <h3>{title}</h3>
      {stations.map((s) => {
        const a = s.at_arrival
        const count = kind === 'bike' ? a.bikes : a.docks
        const p = kind === 'bike' ? a.p_bike : a.p_dock
        return (
          <button key={s.station_id} className={`card ${chosenId === s.station_id ? 'chosen' : ''}`} onClick={() => onChoose(s)}>
            <div className="card-main">
              <strong>{s.name}</strong>
              <span className="muted">
                {kind === 'bike' ? `${s.walk_min} min walk` : `arrive in ${Math.round(s.arrival_min)} min, then ${s.walk_min} min walk`}
              </span>
            </div>
            <div className="card-side">
              <span className={`chance ${p >= 0.8 ? 'good' : p >= 0.5 ? 'ok' : 'bad'}`}>{pct(p)}</span>
              <span className="muted">~{Math.round(count)} {kind === 'bike' ? 'bikes' : 'docks'}</span>
              <span className="muted small">now {kind === 'bike' ? s.now.bikes : s.now.docks}</span>
            </div>
          </button>
        )
      })}
      <p className="muted small">Percent = chance of at least one {kind === 'bike' ? 'bike' : 'open dock'} when you get there.</p>
    </section>
  )
}
