import React, { useEffect, useState } from 'react'
import { Camera, CheckCircle2, ChevronRight, Square, Volume2 } from 'lucide-react'
import { Button, GlassCard, Notice, PhotoTile, StatusChip, useAction } from '../components/ui.jsx'
import { DoseActions } from '../components/DoseActions.jsx'
import { DoseDetailSheet } from '../components/DoseDetailSheet.jsx'
import { dateKey, formatDate, label } from '../domain/medication.js'
import { formatDisplayTime, pluralUnit } from '../domain/medicineCatalog.js'
import { speak, stopSpeaking } from '../services/browser.js'
import { useApp } from '../state/AppState.jsx'

export function Greeting({ name }) {
  const { now, locale, t } = useApp()
  const hour = now.getHours()
  return <div className="greeting"><p>{t(hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening')}</p>
    <h1>{name}</h1><time dateTime={dateKey(now)}>{formatDate(now, locale)}</time></div>
}

export default function Home() {
  const { data, demo, doses, dosesLoading, dosesError, dosesFor, locale, now, error, t } = useApp()
  const { act } = useAction()
  const [speakingId, setSpeakingId] = useState(null)
  const [sheetOpen, setSheetOpen] = useState(false)
  const [selectedDoseId, setSelectedDoseId] = useState(null)

  useEffect(() => () => stopSpeaking(), [])

  const tomorrow = new Date(now)
  tomorrow.setDate(now.getDate() + 1)
  const activeDoses = doses.filter(dose => dose.status !== 'cancelled')
  const dueList = activeDoses.filter(dose => dose.status === 'due' && !(dose.snoozedUntil > now.getTime()))
  const upcoming = activeDoses.find(dose => dose.status === 'upcoming')
    ?? (demo ? dosesFor(dateKey(tomorrow)).find(dose => dose.status === 'upcoming') : undefined)
  const snoozed = activeDoses.find(dose => ['due', 'unconfirmed'].includes(dose.status) && dose.snoozedUntil > now.getTime())
  const unconfirmed = activeDoses.find(dose => dose.status === 'unconfirmed' && !(dose.snoozedUntil > now.getTime()))

  // Prioritize due eligible doses, then today's upcoming dose (never let older unconfirmed hide upcoming), then snoozed/unconfirmed.
  const featured = dueList[0] ?? upcoming ?? snoozed ?? unconfirmed ?? null
  const isSnoozed = featured && ['due', 'unconfirmed'].includes(featured.status) && featured.snoozedUntil > now.getTime()
  const displayStatus = featured ? (isSnoozed ? 'snoozed' : featured.status) : null
  const cardHeading = featured?.status === 'due' && !isSnoozed ? 'Due now' : 'Next medicine'

  const takenCount = activeDoses.filter(dose => dose.status === 'taken').length
  const allTaken = activeDoses.length > 0 && takenCount === activeDoses.length
  const hasMedicines = (data.medicines?.filter(m => !m.archived).length ?? 0) > 0 || activeDoses.length > 0

  const cameraTargetDose = dueList[0] ?? upcoming ?? unconfirmed ?? snoozed ?? null
  const cameraHref = cameraTargetDose ? '/check?dose=' + encodeURIComponent(cameraTargetDose.id) + '&autostart=1' : '/check'
  const sheetDose = activeDoses.find(d => d.id === selectedDoseId) ?? featured

  async function toggleSpeak(dose) {
    if (!dose) return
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

  return <div className="home-minimal">
    <div className="home-top-section">
      <Greeting name={data.patient?.name ?? data.session.name} />
      <Notice>{t(error || dosesError)}</Notice>

      {!demo && dosesLoading && !activeDoses.length ? (
        <GlassCard><p role="status">{t('Loading doses...')}</p></GlassCard>
      ) : featured ? (
        <GlassCard className="compact-med-card">
          <div className="compact-med-top">
            <div className="inline">
              <small className="compact-med-heading">{t(cardHeading)}</small>
              {dueList.length > 1 && <span className="status status-due">{dueList.length} {t('due')}</span>}
            </div>
            <Button variant="soft" className="icon-button compact-speak-btn"
              aria-label={t(speakingId === featured.id ? 'Stop' : 'Listen to reminder')}
              onClick={() => act(() => toggleSpeak(featured))}>
              {speakingId === featured.id ? <Square size={17} aria-hidden /> : <Volume2 size={18} aria-hidden />}
            </Button>
          </div>
          <button type="button" className="compact-med-main" onClick={() => { setSelectedDoseId(featured.id); setSheetOpen(true) }}>
            <PhotoTile medicine={featured.medicine} />
            <div className="compact-med-info">
              <strong className="compact-med-name">{featured.medicine.name}</strong>
              <small>{[label(featured.medicine), `${featured.medicine.quantity} ${pluralUnit(featured.medicine.quantity, featured.medicine.form)}`].filter(Boolean).join(' · ')}</small>
              <div className="compact-med-meta">
                <time>{formatDisplayTime(featured.time)}</time>
                <StatusChip status={displayStatus} />
              </div>
            </div>
            <ChevronRight size={18} className="compact-med-chevron" aria-hidden />
          </button>
          <DoseActions dose={featured} quickOnly />
        </GlassCard>
      ) : allTaken ? (
        <GlassCard className="compact-med-card">
          <div className="media-row">
            <CheckCircle2 size={26} color="#2F7D57" aria-hidden />
            <div>
              <strong>{t("You're all caught up for today.")}</strong>
              <small>{takenCount} {t('of')} {activeDoses.length} {t('doses taken')}</small>
            </div>
          </div>
        </GlassCard>
      ) : !hasMedicines ? (
        <GlassCard className="compact-med-card stack">
          <strong>{t('No medicines added yet')}</strong>
          <div>
            {!data.patient?.linked
              ? <Button variant="soft" to="/pair">{t('Connect with caregiver')}</Button>
              : <Button variant="soft" to="/medicines?add=1">{t('Add medicine')}</Button>}
          </div>
        </GlassCard>
      ) : (
        <GlassCard className="compact-med-card">
          <strong>{t('No medicines scheduled for today.')}</strong>
        </GlassCard>
      )}
    </div>

    <div className="home-camera-stage">
      <Button to={cameraHref} variant="camera" className="home-camera-circle" aria-label={t('Is this the right medicine?')}>
        <Camera size={48} aria-hidden />
      </Button>
      <p className="home-camera-caption">{t('Is this the right medicine?')}</p>
      <div className="home-quick-actions">
        <Button to="/medicines?add=1" variant="primary">{t('Add medicine')}</Button>
        <Button to="/medicines" variant="soft">{t('Medicines')}</Button>
      </div>
    </div>

    {sheetOpen && sheetDose && <DoseDetailSheet
      dose={sheetDose}
      doses={dueList.length > 1 ? dueList : []}
      onSelectDose={d => setSelectedDoseId(d.id)}
      onClose={() => setSheetOpen(false)}
      onRecorded={() => setSheetOpen(false)}
    />}
  </div>
}
