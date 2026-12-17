export default function ConsentBanner({ onAnswer }) {
  return (
    <div className="sheet consent">
      <p><strong>Help DockSense get more accurate?</strong></p>
      <p className="small">
        If you agree, the app saves anonymous usage: which stations you pick and your feedback, with locations
        rounded to about 100 m. No name or account. Data is deleted after 12 months. The app works either way.
      </p>
      <div className="row">
        <button className="primary" onClick={() => onAnswer('yes')}>Share anonymously</button>
        <button onClick={() => onAnswer('no')}>No thanks</button>
      </div>
    </div>
  )
}
