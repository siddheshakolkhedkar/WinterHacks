import React, { useState } from 'react'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { Button, DoseRow, GlassCard, PhotoTile, Sheet, StatusChip } from '../components/ui.jsx'
import { DoseActions } from '../components/DoseActions.jsx'
import { dateKey, formatDate, label, parseDay } from '../domain/medication.js'
import { useApp } from '../state/AppState.jsx'

const statusOrder = ['due', 'upcoming', 'taken', 'skipped', 'unconfirmed']
const symbols = { due: '◷', upcoming: '○', taken: '✓', skipped: '×', unconfirmed: '?' }
export default function Calendar() {
  const { today, locale, dosesFor, t, data } = useApp()
  const [selected, setSelected] = useState(today)
  const [month, setMonth] = useState(() => parseDay(today))
  const [open, setOpen] = useState('')
  const doses = dosesFor(selected)
  const detail = doses.find(dose => dose.id === open)
  const year = month.getFullYear()
  const index = month.getMonth()
  const offset = (new Date(year, index, 1).getDay() + 6) % 7
  const days = new Date(year, index + 1, 0).getDate()
  function changeMonth(delta) {
    const next = new Date(year, index + delta, 1)
    setMonth(next)
    setSelected(dateKey(next))
  }
  return <div className="stack">
    <GlassCard>
      <header className="spread"><h2 aria-live="polite">{formatDate(month, locale, { month: 'long', year: 'numeric' })}</h2><div className="actions">
        <Button className="icon-button" variant="soft" aria-label={t('Previous month')} onClick={() => changeMonth(-1)}><ChevronLeft size={20} /></Button>
        <Button className="icon-button" variant="soft" aria-label={t('Next month')} onClick={() => changeMonth(1)}><ChevronRight size={20} /></Button></div></header>
      <div className="calendar-grid">
        {Array.from({ length: 7 }, (_, weekday) => <span key={'w' + weekday} className="weekday">{formatDate(new Date(2024, 0, weekday + 1), locale, { weekday: 'narrow' })}</span>)}
        {Array.from({ length: offset }, (_, slot) => <span key={'blank' + slot} />)}
        {Array.from({ length: days }, (_, slot) => {
          const day = new Date(year, index, slot + 1)
          const key = dateKey(day)
          const dayDoses = dosesFor(key)
          const statuses = statusOrder.filter(status => dayDoses.some(dose => dose.status === status))
          return <button type="button" key={key} aria-pressed={selected === key} aria-current={today === key ? 'date' : undefined}
            aria-label={[formatDate(day, locale), ...statuses.map(status => t(status[0].toUpperCase() + status.slice(1)))].join(', ')}
            className={'calendar-day ' + (statuses.length === 1 ? 'status-' + statuses[0] : '')}
            onClick={() => setSelected(key)}><span>{slot + 1}</span><span className="day-symbols" aria-hidden="true">{statuses.map(status => <span className={'status-' + status} key={status}>{symbols[status]}</span>)}</span></button>
        })}
      </div>
      <div className="actions calendar-legend">{statusOrder.map(status => <StatusChip key={status} status={status} />)}</div>
    </GlassCard>
    <GlassCard><h2>{formatDate(parseDay(selected), locale)}</h2>
      {doses.length ? doses.map(dose => <DoseRow key={dose.id} dose={dose} onClick={() => setOpen(dose.id)} />) : <p>{t('No doses scheduled')}</p>}</GlassCard>
    {detail && <Sheet centered title={t('Dose details')} onClose={() => setOpen('')}>
      <div className="media-row"><PhotoTile medicine={detail.medicine} /><div><strong>{detail.medicine.name}</strong><p>{label(detail.medicine)}</p></div><StatusChip status={detail.status} /></div>
      <p>{detail.time} · {detail.medicine.quantity} × {detail.medicine.form} · {detail.medicine.release}</p>
      {data.session.role === 'patient' && <DoseActions dose={detail} onRecorded={() => setOpen('')} />}
    </Sheet>}
  </div>
}
