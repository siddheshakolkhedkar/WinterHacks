import React, { useState } from 'react'
import { AlarmClock, Check, X } from 'lucide-react'
import { Button, Notice, PhotoTile, Sheet, useAction } from './ui.jsx'
import { formatDisplayTime, pluralUnit } from '../domain/medicineCatalog.js'
import { isUuid } from '../domain/scanner.js'
import { useApp } from '../state/AppState.jsx'

export function DoseActions({ dose, compact = false, quickOnly = false, onRecorded }) {
  const { data, demo, run, t, now } = useApp()
  const [confirmation, setConfirmation] = useState('')
  const [snoozeOpen, setSnoozeOpen] = useState(false)
  const [feedback, setFeedback] = useState('')
  const { act, pending, error } = useAction()

  if (data?.session?.role !== 'patient') return null
  if (!demo && !isUuid(dose.doseRecordId)) return null
  if (['taken', 'skipped', 'upcoming', 'cancelled'].includes(dose.status)) return null

  const formattedTime = formatDisplayTime(dose.time)
  const qtyText = `${dose.medicine.quantity} ${pluralUnit(dose.medicine.quantity, dose.medicine.form)}`
  const isSnoozed = dose.snoozedUntil > now.getTime()

  async function record(status, snoozeMinutes = 10) {
    let response
    if (demo) {
      await run('mutate', 'dose', { dose, status })
      setFeedback(status === 'taken' ? t('Marked as taken') : status === 'skipped' ? t('Dose skipped') : t('Reminder postponed'))
    } else if (status === 'taken') {
      response = await run('confirmDose', dose.doseRecordId)
      setFeedback(t('Marked as taken'))
    } else if (status === 'skipped') {
      response = await run('skipDose', dose.doseRecordId)
      setFeedback(t('Dose skipped'))
    } else if (status === 'snooze') {
      response = await run('snoozeDose', dose.doseRecordId, snoozeMinutes)
      setFeedback(t('Reminder postponed'))
    }
    setConfirmation('')
    setSnoozeOpen(false)
    onRecorded?.(response?.dose)
  }

  return <>
    <div className={quickOnly ? 'actions compact-med-actions' : 'actions'}>
      <Button disabled={pending} onClick={() => setConfirmation('taken')}>
        <Check size={17} aria-hidden />{t(quickOnly ? 'Taken' : "I've taken it")}
      </Button>
      {compact && !quickOnly && <Button variant="soft" disabled={pending || isSnoozed} onClick={() => setSnoozeOpen(true)}>
        <AlarmClock size={17} aria-hidden />{t('Remind me later')}
      </Button>}
      <Button variant="soft" disabled={pending} onClick={() => setConfirmation('skipped')}>
        <X size={17} aria-hidden />{t(quickOnly ? 'Skip' : 'Skip dose')}
      </Button>
    </div>
    <Notice>{t(error) || feedback}</Notice>

    {confirmation && <Sheet centered title={t(confirmation === 'taken' ? 'Have you taken this medicine?' : 'Skip this dose?')}
      onClose={() => { if (!pending) setConfirmation('') }}>
      <div className="media-row">
        <PhotoTile medicine={dose.medicine} />
        <div>
          <strong>{dose.medicine.name}</strong>
          <small>{qtyText} · {formattedTime}</small>
        </div>
      </div>
      <div className="actions">
        <Button variant="soft" disabled={pending} onClick={() => setConfirmation('')}>{t('Go back')}</Button>
        <Button disabled={pending} onClick={() => act(() => record(confirmation))}>
          {pending ? t('Please wait…') : t(confirmation === 'taken' ? "Yes, I've taken it" : 'Skip dose')}
        </Button>
      </div>
    </Sheet>}

    {snoozeOpen && <Sheet centered title={t('Remind me later')} onClose={() => { if (!pending) setSnoozeOpen(false) }}>
      <p>{dose.medicine.name} · {formattedTime}</p>
      <div className="stack">
        {[5, 10, 15].map(minutes => <Button key={minutes} variant="soft" disabled={pending}
          onClick={() => act(() => record('snooze', minutes))}>
          {t('In')} {minutes} {t('minutes')}
        </Button>)}
      </div>
      <Button variant="soft" disabled={pending} onClick={() => setSnoozeOpen(false)}>{t('Go back')}</Button>
    </Sheet>}
  </>
}
