import React from 'react'
import { ArrowRight, BellRing, CalendarDays, Camera, Check, Package, ScanLine, Snowflake, Users, Volume2 } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { Button, GlassCard, Notice, useAction } from '../components/ui.jsx'
import { useApp } from '../state/AppState.jsx'

const steps = [
  [Users, 'Family sets it up', 'Add medicines and daily times, then send a simple invitation.'],
  [Camera, 'She checks with the camera', 'Hold up the medicine pack and check the label against the scheduled dose.'],
  [BellRing, 'Family stays informed', 'If a dose stays unconfirmed, the caregiver can see it in their overview.'],
]
const features = [
  [Volume2, 'Spoken reminders in English, हिंदी and मराठी', 'Hear reminders in your preferred language when spoken playback is enabled.'],
  [ScanLine, 'Medicine check with three results', 'See Correct, Wrong or Not sure based on the available label information.'],
  [BellRing, 'Unconfirmed-dose family alert', 'Caregivers can see when a scheduled dose is still unconfirmed.'],
  [Snowflake, 'Cold Wave Care mode', 'Bring family alerts and optional refill warnings forward on cold days.'],
  [CalendarDays, 'Monthly calendar with colour and icons', 'Review taken, skipped, unconfirmed and upcoming doses at a glance.'],
  [Package, 'Low-stock warning', 'Track remaining tablets or units and see how many days they may last.'],
]

const snowflakes = [
  [4, 10, 0.42, 22, -6, 22],
  [12, 17, 0.53, 30, -21, -26],
  [20, 8, 0.35, 20, -14, 17],
  [29, 13, 0.47, 26, -3, -28],
  [37, 10, 0.37, 23, -18, 19],
  [45, 20, 0.48, 33, -12, -23],
  [54, 9, 0.44, 19, -4, 24],
  [62, 15, 0.5, 27, -22, 31],
  [70, 11, 0.36, 25, -11, -18],
  [78, 19, 0.54, 32, -28, 26],
  [87, 8, 0.41, 21, -8, -20],
  [95, 14, 0.46, 28, -17, 21],
  [8, 22, 0.49, 34, -13, -32],
  [25, 10, 0.37, 24, -19, 24],
  [48, 12, 0.43, 26, -24, -17],
  [58, 16, 0.53, 29, -9, 27],
  [73, 9, 0.39, 22, -16, -24],
  [91, 12, 0.47, 24, -2, -29],
]

export function Brand() {
  return <span className="brand"><span className="brand-icon"><Snowflake size={20} /></span>Medicine Assistant</span>
}

export default function Landing() {
  const { run, demo } = useApp()
  const navigate = useNavigate()
  const { act, error, pending } = useAction()
  return <main className="landing">
    <div className="landing-snow" aria-hidden="true">
      {snowflakes.map(([left, size, opacity, duration, delay, drift]) => (
        <Snowflake key={left} size={size} style={{
          left: left + '%',
          opacity,
          animationDuration: duration + 's',
          animationDelay: delay + 's',
          '--snow-drift': drift + 'px',
        }} />
      ))}
    </div>
    <header className="glass landing-header">
      <Link to="/" aria-label="Medicine Assistant home"><Brand /></Link>
      <nav aria-label="Page sections">{[['How it works', 'how'], ['Features', 'features'], ['Cold Wave Care', 'cold']].map(([text, id]) =>
        <button key={id} type="button" onClick={() => document.getElementById(id)?.scrollIntoView({ block: 'start' })}>{text}</button>)}</nav>
      <Button to="/start">Try now <ArrowRight size={16} /></Button>
    </header>
    <section className="hero">
      <div className="hero-copy">
        <span className="glass eyebrow"><Snowflake size={14} /> Winter care, made simple</span>
        <h1>Warm care for<br className="desktop-break" /> cold days.</h1>
        <p>Spoken reminders, a camera that checks medicine labels, and family alerts when a dose goes unconfirmed.</p>
        <div className="actions"><Button to="/start">Try now <ArrowRight size={17} /></Button><Button variant="soft" onClick={() => document.getElementById('how')?.scrollIntoView({ block: 'start' })}>See how it works</Button></div>
      </div>
      <div className="hero-demo" aria-hidden="true">
        <div className="glass phone-preview">
          <small>Good morning</small><strong>Meera</strong>
          <div className="glass phone-dose"><small>Next medicine</small><b>Metformin</b><small>500 mg</small><small>1:00 PM · 1 tablet</small></div>
          <span className="phone-camera"><Camera size={27} /></span>
          <small>Is this the right medicine?</small>
        </div>
        <span className="glass preview-chip chip-dose">Next: Metformin 500 mg · 1:00 PM</span>
        <span className="glass preview-chip chip-right"><Check size={14} /> Right medicine</span>
        <span className="glass preview-chip chip-family"><BellRing size={14} /> Family alerted</span>
      </div>
    </section>
    <section id="how"><h2>How it works</h2><div className="landing-grid">{steps.map(([Icon, title, detail], index) =>
      <GlassCard key={title}><span className="step"><Icon size={18} />Step {index + 1}</span><h3>{title}</h3><p>{detail}</p></GlassCard>)}</div></section>
    <section id="features"><h2>Built for calm daily routines</h2><div className="landing-grid">{features.map(([Icon, title, detail]) =>
      <GlassCard key={title}><Icon size={21} aria-hidden /><h3>{title}</h3><p>{detail}</p></GlassCard>)}</div></section>
    <GlassCard id="cold" className="cold-card landing-callout"><div><h2><Snowflake size={22} />Cold Wave Care</h2><ul><li>Earlier family alerts</li><li>Optional early refill warnings</li><li>A gentle keep-warm note</li></ul></div>
      {demo && <Button disabled={pending} onClick={() => act(async () => { await run('demo', 'patient'); await run('mutate', 'preferences', { mode: 'demo' }); navigate('/patient') })}>Try the cold-mode demo <ArrowRight size={17} /></Button>}
      <Notice>{error}</Notice>
    </GlassCard>
    <GlassCard className="landing-callout"><div><h2>Ready to try it?</h2><p>Set up a medication schedule or join a caregiver’s invitation.</p></div><Button to="/start">Try now <ArrowRight size={16} /></Button></GlassCard>
    <footer><p>Medicine Assistant helps you check medicine labels and follow your schedule.</p><p>Built for the WeMakeDevs × AWS Winter Hackathon.</p></footer>
  </main>
}
