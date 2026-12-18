import React, { useState } from 'react'
import { Camera, Check, Volume2 } from 'lucide-react'
import { Button, Confirm, Notice, useAction } from './ui.jsx'
import { useApp } from '../state/AppState.jsx'
import { speak } from '../services/browser.js'
import { isUuid } from '../domain/scanner.js'

export function DoseActions({ dose, compact = false, onRecorded }) {
  const { data, demo, run, t, locale, preferences, now } = useApp()
  const [confirmation, setConfirmation] = useState('')
  const { act, pending, error } = useAction()
  if (data?.session?.role !== 'patient') return null
  if (!demo && !isUuid(dose.doseRecordId)) return null
  if (['taken', 'skipped', 'upcoming', 'cancelled'].includes(dose.status)) return null
  const record = async status => {
    let response
    if (demo) {
      await run('mutate', 'dose', { dose, status })
    } else if (status === 'taken') {
      response = await run('confirmDose', dose.doseRecordId)
    } else if (status === 'skipped') {
      response = await run('skipDose', dose.doseRecordId)
    } else if (status === 'snooze') {
      response = await run('snoozeDose', dose.doseRecordId, 10)
    }
    onRecorded?.(response?.dose)
  }
  return <>
    <div className="actions">
      {compact && <Button variant="soft" to={'/check?dose=' + encodeURIComponent(dose.id)}><Camera size={16} />{t('Check')}</Button>}
      <Button disabled={pending} onClick={() => setConfirmation('taken')}><Check size={16} />{t('Taken')}</Button>
      {compact && <Button variant="soft" onClick={() => act(async () => {
        if (!preferences.speech) throw new Error('Enable spoken reminders in Settings to hear this dose.')
        await speak(dose.medicine.name + ', ' + dose.time, locale)
      })}><Volume2 size={16} />{t('Listen')}</Button>}
      {compact && <Button variant="soft" disabled={pending || dose.snoozedUntil > now.getTime()} onClick={() => act(() => record('snooze'))}>{t('Snooze')}</Button>}
      <Button variant="soft" disabled={pending} onClick={() => setConfirmation('skipped')}>{t('Skip')}</Button>
    </div>
    <Notice>{t(error)}</Notice>
    {confirmation && <Confirm title={t(confirmation === 'taken' ? 'Record this dose as taken?' : 'Skip this dose?')}
      onClose={() => setConfirmation('')} onConfirm={() => record(confirmation)}>{dose.medicine.name} · {dose.time}</Confirm>}
  </>
}
