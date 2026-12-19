import React from 'react'
import { Bell, Camera, Clock3, Pill } from 'lucide-react'
import { Button, GlassCard, Notice, PhotoTile, StatusChip, useAction } from '../components/ui.jsx'
import { DoseActions } from '../components/DoseActions.jsx'
import { ColdCard } from '../components/ColdCard.jsx'
import { dateKey, formatDate, formatIstTime, label } from '../domain/medication.js'
import { notificationPermission } from '../services/browser.js'
import { useApp } from '../state/AppState.jsx'

export function Greeting({ name }) {
  const { now, locale, t } = useApp()
  const hour = now.getHours()
  return <div className="greeting"><p>{t(hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening')}</p>
    <h1>{name}</h1><time dateTime={dateKey(now)}>{formatDate(now, locale)}</time></div>
}

export default function Home() {
  const { data, demo, doses, dosesLoading, dosesError, dosesFor, locale, now, preferences, run, pushError, setPushEnabled, t } = useApp()
  const { act, pending, error } = useAction()
  const tomorrow = new Date(now)
  tomorrow.setDate(now.getDate() + 1)
  const activeDoses = doses.filter(dose => dose.status !== 'cancelled')
  const due = activeDoses.filter(dose => ['due', 'unconfirmed'].includes(dose.status) && !(dose.snoozedUntil > now.getTime())).at(-1)
  const snoozed = activeDoses.find(dose => ['due', 'unconfirmed'].includes(dose.status) && dose.snoozedUntil > now.getTime())
  const next = activeDoses.find(dose => dose.status === 'upcoming') ?? (demo ? dosesFor(dateKey(tomorrow)).find(dose => dose.status === 'upcoming') : undefined)
  const completedCount = activeDoses.filter(dose => ['taken', 'skipped'].includes(dose.status)).length
  const dateLabel = next && next.day === dateKey(tomorrow) ? formatDate(tomorrow, locale, { weekday: 'short' }) + ' · ' : ''
  return <div className="stack home-stack">
    <div className="home-top">
      <Greeting name={data.patient?.name ?? data.session.name} />
      <Button variant="soft" className="reminder-pill" disabled={pending || preferences.notifications} onClick={() => act(async () => {
        if (demo) { await notificationPermission(); await run('mutate', 'preferences', { notifications: true }) }
        else await setPushEnabled(true)
      })}>
        <Bell size={15} />{t(preferences.notifications ? 'Reminders enabled' : 'Enable reminders')}</Button>
    </div>
    <Notice>{t(error || pushError || dosesError)}</Notice>
    {data.session.needs_credentials && <GlassCard className="stack">
      <p>{t('Create credentials to log in again after signing out.')}</p>
      <div><Button variant="soft" to="/settings">{t('Set up login credentials')}</Button></div>
    </GlassCard>}
    <ColdCard />
    {!demo && dosesLoading && !activeDoses.length && <GlassCard><p>{t('Loading doses...')}</p></GlassCard>}
    {due && <GlassCard className="due-card">
      <div className="media-row"><PhotoTile medicine={due.medicine} /><div><h2>{due.medicine.name}</h2><small>{label(due.medicine)} · {due.time}</small></div><StatusChip status={due.status} /></div>
      <DoseActions dose={due} compact />
    </GlassCard>}
    <GlassCard className="next-card">
      <div className="spread">
        <h2>{t('Next medicine')}</h2>
        {next ? <small className="inline"><Clock3 size={14} />{dateLabel}{next.time} · {next.medicine.quantity} × {next.medicine.form}</small>
          : activeDoses.length > 0 ? <small>{completedCount}/{activeDoses.length} {t('Taken')}</small>
            : <Pill size={16} aria-hidden />}
      </div>
      {next ? <p className="next-summary"><strong>{next.medicine.name}</strong><span> · {label(next.medicine)}</span></p>
        : snoozed ? <p className="next-summary"><strong>{snoozed.medicine.name}</strong><span> · {t('Snoozed until')} {formatIstTime(snoozed.snoozedUntil)}</span></p>
          : <p>{t(activeDoses.length > 0 && completedCount === activeDoses.length ? 'All doses completed' : activeDoses.length === 0 ? 'No doses scheduled' : 'No upcoming doses')}</p>}
    </GlassCard>
    <div className="home-camera-wrap">
      <Button to={due ? '/check?dose=' + encodeURIComponent(due.id) : '/check'} variant="camera" className="home-camera" aria-label={t('Is this the right medicine?')}><Camera size={44} /></Button>
      <p className="camera-label">{t('Is this the right medicine?')}</p>
    </div>
    {data.patient && <div className="actions">
      <Button to="/medicines?add=1">{t('Add medicine')}</Button>
      <Button variant="soft" to="/medicines">{t('Medicines')}</Button>
    </div>}
  </div>
}
