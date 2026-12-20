import React, { useEffect, useState } from 'react'
import { Bell, Camera, CheckCircle2, ChevronRight, Clock3, Pill, Square, Volume2 } from 'lucide-react'
import { Button, DoseRow, GlassCard, Notice, PhotoTile, Sheet, StatusChip, useAction } from '../components/ui.jsx'
import { DoseActions } from '../components/DoseActions.jsx'
import { ColdCard } from '../components/ColdCard.jsx'
import { dateKey, formatDate, formatIstTime, label } from '../domain/medication.js'
import { formatDisplayTime, pluralUnit } from '../domain/medicineCatalog.js'
import { notificationPermission, speak, stopSpeaking } from '../services/browser.js'
import { useApp } from '../state/AppState.jsx'

export function Greeting({ name }) {
  const { now, locale, t } = useApp()
  const hour = now.getHours()
  return <div className="greeting"><p>{t(hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening')}</p>
    <h1>{name}</h1><time dateTime={dateKey(now)}>{formatDate(now, locale)}</time></div>
}

function dueInText(startsMs, nowMs, t) {
  const diffMin = Math.round((startsMs - nowMs) / 60000)
  if (diffMin <= 0) return ''
  if (diffMin < 60) return `${t('Due in')} ${diffMin} ${pluralUnit(diffMin, t('minute'), t('minutes'))}`
  const hours = Math.round(diffMin / 60)
  return `${t('Due in')} ${hours} ${pluralUnit(hours, t('hour'), t('hours'))}`
}

export default function Home() {
  const { data, demo, doses, dosesLoading, dosesError, dosesFor, locale, now, preferences, run, pushError, setPushEnabled, t } = useApp()
  const { act, pending, error } = useAction()
  const [selectedDueId, setSelectedDueId] = useState(null)
  const [speakingId, setSpeakingId] = useState(null)
  const [enlargedPhoto, setEnlargedPhoto] = useState(null)
  const [timelineExpanded, setTimelineExpanded] = useState(false)
  const [detailDose, setDetailDose] = useState(null)

  useEffect(() => () => stopSpeaking(), [])

  const tomorrow = new Date(now)
  tomorrow.setDate(now.getDate() + 1)
  const activeDoses = doses.filter(dose => dose.status !== 'cancelled')
  const dueList = activeDoses.filter(dose => ['due', 'unconfirmed'].includes(dose.status) && !(dose.snoozedUntil > now.getTime()))
  const primaryDue = dueList.find(d => d.id === selectedDueId) ?? dueList[0] ?? null
  const snoozed = !primaryDue ? activeDoses.find(dose => ['due', 'unconfirmed'].includes(dose.status) && dose.snoozedUntil > now.getTime()) : null
  const next = activeDoses.find(dose => dose.status === 'upcoming') ?? (demo ? dosesFor(dateKey(tomorrow)).find(dose => dose.status === 'upcoming') : undefined)
  const takenCount = activeDoses.filter(dose => dose.status === 'taken').length
  const allTaken = activeDoses.length > 0 && takenCount === activeDoses.length
  const allResolved = activeDoses.length > 0 && activeDoses.every(d => ['taken', 'skipped', 'unconfirmed'].includes(d.status)) && !primaryDue && !snoozed
  const hasMedicines = (data.medicines?.filter(m => !m.archived).length ?? 0) > 0 || activeDoses.length > 0
  const dateLabel = next && next.day === dateKey(tomorrow) ? formatDate(tomorrow, locale, { weekday: 'short' }) + ' · ' : ''
  const visibleTimeline = timelineExpanded ? activeDoses : activeDoses.slice(0, 4)

  async function toggleSpeak(dose) {
    if (speakingId === dose.id) {
      stopSpeaking()
      setSpeakingId(null)
      return
    }
    setSpeakingId(dose.id)
    try {
      const qty = `${dose.medicine.quantity} ${pluralUnit(dose.medicine.quantity, dose.medicine.form)}`
      await speak(`${dose.medicine.name}, ${qty}, ${formatDisplayTime(dose.time)}`, locale)
    } finally {
      setSpeakingId(null)
    }
  }

  return <div className="stack home-stack">
    <div className="home-top">
      <Greeting name={data.patient?.name ?? data.session.name} />
    </div>

    {!preferences.notifications && <GlassCard className="reminder-prompt">
      <small>{t("Turn on reminders so you don't miss a notification.")}</small>
      <Button variant="soft" disabled={pending} onClick={() => act(async () => {
        if (demo) { await notificationPermission(); await run('mutate', 'preferences', { notifications: true }) }
        else await setPushEnabled(true)
      })}><Bell size={16} aria-hidden />{t('Enable reminders')}</Button>
    </GlassCard>}

    <Notice>{t(error || pushError || dosesError)}</Notice>
    {data.session.needs_credentials && <GlassCard className="stack">
      <p>{t('Create credentials to log in again after signing out.')}</p>
      <div><Button variant="soft" to="/settings">{t('Set up login credentials')}</Button></div>
    </GlassCard>}

    {!demo && dosesLoading && !activeDoses.length && <GlassCard><p role="status">{t('Loading doses...')}</p></GlassCard>}

    {/* PRIMARY MEDICINE REMINDER CARD */}
    {primaryDue && <GlassCard className="due-card due-card-urgent stack">
      <div className="spread">
        <span className="status status-due">
          {t(primaryDue.status === 'unconfirmed' ? "We haven't received your confirmation." : "It's time for your medicine")}
        </span>
        {dueList.length > 1 && <span className="status status-unconfirmed">{dueList.length} {t('medicines due')}</span>}
      </div>

      {dueList.length > 1 && <div className="actions" role="tablist" aria-label={t('Choose a scheduled dose')}>
        {dueList.map(item => <Button key={item.id} variant={item.id === primaryDue.id ? 'primary' : 'soft'}
          onClick={() => setSelectedDueId(item.id)}>{item.medicine.name} · {formatDisplayTime(item.time)}</Button>)}
      </div>}

      <div className="media-row">
        {primaryDue.medicine.photo ? <button type="button" className="photo-enlarge-btn" aria-label={t('Enlarge medicine photo')}
          onClick={() => setEnlargedPhoto({ src: primaryDue.medicine.photo, name: primaryDue.medicine.name })}>
          <PhotoTile medicine={primaryDue.medicine} />
        </button> : <PhotoTile medicine={primaryDue.medicine} />}
        <div>
          <p className="due-time-hero">{formatDisplayTime(primaryDue.time)}</p>
          <h2 className="due-med-name">{primaryDue.medicine.name}</h2>
          <small>{[label(primaryDue.medicine), `${primaryDue.medicine.quantity} ${pluralUnit(primaryDue.medicine.quantity, primaryDue.medicine.form)}`].filter(Boolean).join(' · ')}</small>
        </div>
        <StatusChip status={primaryDue.status} />
      </div>

      <Button to={'/check?dose=' + encodeURIComponent(primaryDue.id) + '&autostart=1'} variant="camera" className="check-cta">
        <Camera size={20} aria-hidden />{t('Check my medicine')}
      </Button>

      <div className="actions">
        <Button variant="soft" onClick={() => act(() => toggleSpeak(primaryDue))}>
          {speakingId === primaryDue.id ? <><Square size={16} aria-hidden />{t('Stop')}</> : <><Volume2 size={16} aria-hidden />{t('Listen to reminder')}</>}
        </Button>
      </div>

      <DoseActions dose={primaryDue} compact />
    </GlassCard>}

    {!primaryDue && snoozed && <GlassCard className="stack">
      <div className="spread">
        <span className="status status-snoozed">{t('Reminder postponed')}</span>
        <small>{t('Scheduled')}: {formatDisplayTime(snoozed.time)}</small>
      </div>
      <div className="media-row">
        <PhotoTile medicine={snoozed.medicine} />
        <div>
          <h2 className="due-med-name">{snoozed.medicine.name}</h2>
          <p>{t('Next reminder at')} <strong>{formatDisplayTime(formatIstTime(snoozed.snoozedUntil))}</strong></p>
        </div>
      </div>
      <DoseActions dose={snoozed} compact />
    </GlassCard>}

    {!primaryDue && !snoozed && next && <GlassCard className="stack">
      <div className="spread">
        <span className="status status-upcoming"><Clock3 size={14} aria-hidden />{t('Next medicine')}</span>
        <StatusChip status="upcoming" />
      </div>
      <div className="media-row">
        <PhotoTile medicine={next.medicine} />
        <div>
          <p className="due-time-hero">{dateLabel}{formatDisplayTime(next.time)}</p>
          <h2 className="due-med-name">{next.medicine.name}</h2>
          <small>{[label(next.medicine), `${next.medicine.quantity} ${pluralUnit(next.medicine.quantity, next.medicine.form)}`].filter(Boolean).join(' · ')}</small>
          {dueInText(next.starts, now.getTime(), t) && <small>{dueInText(next.starts, now.getTime(), t)}</small>}
        </div>
      </div>
      <Button to={'/check?dose=' + encodeURIComponent(next.id)} variant="soft" className="check-cta">
        <Camera size={19} aria-hidden />{t('Check my medicine')}
      </Button>
    </GlassCard>}

    {!primaryDue && !snoozed && !next && !dosesLoading && (
      allTaken ? <GlassCard className="stack">
        <div className="media-row"><CheckCircle2 size={28} color="#2F7D57" aria-hidden /><div><h2>{t("You're all caught up for today.")}</h2>
          <small>{takenCount} {t('of')} {activeDoses.length} {t('doses taken')}</small></div></div>
      </GlassCard>
      : allResolved ? <GlassCard className="stack">
        <h2>{t("Today's medicines")}</h2>
        <p>{takenCount} {t('of')} {activeDoses.length} {t('doses taken')}</p>
      </GlassCard>
      : !hasMedicines ? <GlassCard className="stack">
        <h2>{t('No medicines added yet.')}</h2>
        <div className="actions">
          <Button to="/medicines?add=1">{t('Add medicine')}</Button>
          {!data.patient?.linked && <Button variant="soft" to="/pair">{t('Connect with caregiver')}</Button>}
          <Button variant="soft" to="/medicines">{t('View my medicines')}</Button>
        </div>
      </GlassCard>
      : <GlassCard><h2>{t('No medicines scheduled for today.')}</h2></GlassCard>
    )}

    {/* TODAY'S MEDICINES TIMELINE */}
    {activeDoses.length > 0 && <GlassCard className="stack">
      <div className="spread">
        <h2>{t("Today's medicines")}</h2>
        <small>{takenCount} {t('of')} {activeDoses.length} {t('doses taken')}</small>
      </div>
      <progress max={Math.max(1, activeDoses.length)} value={takenCount} aria-label={t("Today's progress")} />
      <div>
        {visibleTimeline.map(item => {
          const isSnoozed = ['due', 'unconfirmed'].includes(item.status) && item.snoozedUntil > now.getTime()
          return <DoseRow key={item.id} dose={{ ...item, time: formatDisplayTime(item.time), status: isSnoozed ? 'snoozed' : item.status }}
            onClick={() => setDetailDose(item)} />
        })}
      </div>
      {activeDoses.length > 4 && <Button variant="soft" onClick={() => setTimelineExpanded(v => !v)}>
        {t(timelineExpanded ? 'Show less' : 'View all')} ({activeDoses.length})
      </Button>}
    </GlassCard>}

    <ColdCard />

    {data.patient && <GlassCard>
      <Button to="/medicines" variant="soft" className="shortcut-card" style={{ width: '100%' }}>
        <span className="inline"><Pill size={20} aria-hidden /><span><strong>{t('My medicines')}</strong><small>{t('View and manage your medicines')}</small></span></span>
        <ChevronRight size={20} aria-hidden />
      </Button>
    </GlassCard>}

    {enlargedPhoto && <Sheet centered title={enlargedPhoto.name} onClose={() => setEnlargedPhoto(null)}>
      <img className="photo-full" src={enlargedPhoto.src} alt={enlargedPhoto.name} />
      <Button variant="soft" onClick={() => setEnlargedPhoto(null)}>{t('Close')}</Button>
    </Sheet>}

    {detailDose && <Sheet centered title={t('Dose details')} onClose={() => setDetailDose(null)}>
      <div className="media-row">
        <PhotoTile medicine={detailDose.medicine} />
        <div><strong>{detailDose.medicine.name}</strong><small>{formatDisplayTime(detailDose.time)} · {detailDose.medicine.quantity} {pluralUnit(detailDose.medicine.quantity, detailDose.medicine.form)}</small></div>
        <StatusChip status={detailDose.status} />
      </div>
      <DoseActions dose={detailDose} onRecorded={() => setDetailDose(null)} />
    </Sheet>}
  </div>
}
