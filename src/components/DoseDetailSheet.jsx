import React, { useEffect, useState } from 'react'
import { Square, Volume2 } from 'lucide-react'
import { Button, PhotoTile, Sheet, StatusChip, useAction } from './ui.jsx'
import { DoseActions } from './DoseActions.jsx'
import { formatIstTime, label } from '../domain/medication.js'
import { formatDisplayTime, pluralUnit } from '../domain/medicineCatalog.js'
import { speak, stopSpeaking } from '../services/browser.js'
import { useApp } from '../state/AppState.jsx'

export function DoseDetailSheet({ dose, doses = [], onSelectDose, onClose, onRecorded }) {
  const { locale, now, t } = useApp()
  const { act } = useAction()
  const [speaking, setSpeaking] = useState(false)
  const [enlarged, setEnlarged] = useState(false)

  useEffect(() => () => stopSpeaking(), [])

  if (!dose) return null

  const formattedTime = formatDisplayTime(dose.time)
  const qtyText = `${dose.medicine.quantity} ${pluralUnit(dose.medicine.quantity, dose.medicine.form)}`
  const strengthText = label(dose.medicine)
  const isSnoozed = ['due', 'unconfirmed'].includes(dose.status) && dose.snoozedUntil > now.getTime()
  const displayStatus = isSnoozed ? 'snoozed' : dose.status

  async function toggleSpeak() {
    if (speaking) {
      stopSpeaking()
      setSpeaking(false)
      return
    }
    setSpeaking(true)
    try {
      await speak(`${dose.medicine.name}, ${qtyText}, ${formattedTime}`, locale)
    } finally {
      setSpeaking(false)
    }
  }

  return <>
    <Sheet centered title={t('Dose details')} onClose={() => { stopSpeaking(); onClose() }}>
      {doses.length > 1 && onSelectDose && <div className="actions" role="tablist" aria-label={t('Choose a scheduled dose')}>
        {doses.map(item => <Button key={item.id} variant={item.id === dose.id ? 'primary' : 'soft'}
          onClick={() => onSelectDose(item)}>{item.medicine.name} · {formatDisplayTime(item.time)}</Button>)}
      </div>}

      <div className="media-row">
        {dose.medicine.photo ? <button type="button" className="photo-enlarge-btn" aria-label={t('Enlarge medicine photo')}
          onClick={() => setEnlarged(true)}><PhotoTile medicine={dose.medicine} /></button>
          : <PhotoTile medicine={dose.medicine} />}
        <div>
          <strong>{dose.medicine.name}</strong>
          <small>{[strengthText, qtyText].filter(Boolean).join(' · ')}</small>
          <small>{formattedTime}</small>
        </div>
        <StatusChip status={displayStatus} />
      </div>

      {isSnoozed && <p className="field-hint">
        {t('Next reminder at')} <strong>{formatDisplayTime(formatIstTime(dose.snoozedUntil))}</strong>
      </p>}
      {(dose.mealInstruction || dose.instructions) && <p className="field-hint">
        {[dose.mealInstruction, dose.instructions].filter(Boolean).join(' · ')}
      </p>}

      <div>
        <Button variant="soft" onClick={() => act(toggleSpeak)}>
          {speaking ? <><Square size={16} aria-hidden />{t('Stop')}</> : <><Volume2 size={16} aria-hidden />{t('Listen to reminder')}</>}
        </Button>
      </div>

      <DoseActions dose={dose} compact onRecorded={updated => { stopSpeaking(); onRecorded?.(updated) }} />
    </Sheet>

    {enlarged && dose.medicine.photo && <Sheet centered title={dose.medicine.name} onClose={() => setEnlarged(false)}>
      <img className="photo-full" src={dose.medicine.photo} alt={dose.medicine.name} />
      <Button variant="soft" onClick={() => setEnlarged(false)}>{t('Close')}</Button>
    </Sheet>}
  </>
}
