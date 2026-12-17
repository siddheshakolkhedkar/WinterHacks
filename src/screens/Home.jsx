import React from 'react'
import { Bell, Camera, Clock3, Pill } from 'lucide-react'
import { Button, GlassCard, Notice, PhotoTile, StatusChip, useAction } from '../components/ui.jsx'
import { DoseActions } from '../components/DoseActions.jsx'
import { ColdCard } from '../components/ColdCard.jsx'
import { dateKey, formatDate, label } from '../domain/medication.js'
import { notificationPermission } from '../services/browser.js'
import { useApp } from '../state/AppState.jsx'

export function Greeting({ name }) {
  const { now, locale, t } = useApp()
  const hour = now.getHours()
  return <div className="greeting"><p>{t(hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening')}</p>
    <h1>{name}</h1><time dateTime={dateKey(now)}>{formatDate(now, locale)}</time></div>
}

export default function Home() {
  const { data, doses, dosesFor, locale, now, preferences, run, t } = useApp()
  const { act, pending, error } = useAction()
  const tomorrow = new Date(now)
  tomorrow.setDate(now.getDate() + 1)
  const due = doses.filter(dose => ['due', 'unconfirmed'].includes(dose.status) && !(dose.snoozedUntil > now.getTime())).at(-1)
  const next = doses.find(dose => dose.status === 'upcoming') ?? dosesFor(dateKey(tomorrow)).find(dose => dose.status === 'upcoming')
  const dateLabel = next && next.day === dateKey(tomorrow) ? formatDate(tomorrow, locale, { weekday: 'short' }) + ' · ' : ''
  return <div className="stack">
    <Greeting name={data.patient?.name ?? data.session.name} />
    <div><Button variant="soft" disabled={pending} onClick={() => act(async () => { await notificationPermission(); await run('mutate', 'preferences', { notifications: true }) })}>
      <Bell size={17} />{t(preferences.notifications ? 'Reminders enabled' : 'Enable reminders')}</Button><Notice>{error}</Notice></div>
    <ColdCard />
    {due && <GlassCard className="due-card">
      <div className="media-row"><PhotoTile medicine={due.medicine} /><div><h2>{due.medicine.name}</h2><small>{label(due.medicine)} · {due.time}</small></div><StatusChip status={due.status} /></div>
      <DoseActions dose={due} compact />
    </GlassCard>}
    <GlassCard className="next-card">
      <div className="spread"><h2>{t('Next medicine')}</h2><Pill aria-hidden /></div>
      {next ? <><h3>{next.medicine.name}</h3><p>{label(next.medicine)}</p><p className="inline"><Clock3 size={16} />{dateLabel}{next.time} · {next.medicine.quantity} × {next.medicine.form}</p></> : <p>{t('No upcoming doses')}</p>}
    </GlassCard>
    <Button to={due ? '/check?dose=' + encodeURIComponent(due.id) : '/check'} variant="camera" className="home-camera" aria-label={t('Is this the right medicine?')}><Camera size={49} /></Button>
    <p className="camera-label">{t('Is this the right medicine?')}</p>
  </div>
}
