import { useState } from 'react'

// One tap to answer, a second question only if something went wrong, always skippable.
const QUESTIONS = {
  bike: { q: 'Was there a working bike?', why: ['No bikes', 'Bikes broken', 'Station closed'] },
  dock: { q: 'Did you dock at your first pick?', why: ['It was full', 'Broken docks', 'Changed my mind'] },
  plan: { q: 'Did the plan work?', why: ['Pickup failed', 'Drop-off failed', 'Ride took longer'] },
}

export default function FeedbackSheet({ path, onSubmit, onSkip }) {
  const [stage, setStage] = useState('ask')
  const { q, why } = QUESTIONS[path]
  return (
    <div className="sheet" role="dialog" aria-label="Feedback">
      {stage === 'ask' && (
        <>
          <p className="sheet-q">{q}</p>
          <div className="row">
            <button className="primary" onClick={() => onSubmit('yes')}>Yes</button>
            <button onClick={() => setStage('why')}>No</button>
          </div>
        </>
      )}
      {stage === 'why' && (
        <>
          <p className="sheet-q">What went wrong?</p>
          <div className="col">
            {why.map((w) => <button key={w} onClick={() => onSubmit('no', w)}>{w}</button>)}
          </div>
        </>
      )}
      <button className="link" onClick={onSkip}>Skip</button>
    </div>
  )
}
