import React, { useEffect, useState } from 'react'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { Button, DoseRow, GlassCard, Notice, PhotoTile, Sheet, StatusChip } from '../components/ui.jsx'
import { DoseActions } from '../components/DoseActions.jsx'
import { dateKey, formatDate, label, mapBackendDose, parseDay } from '../domain/medication.js'
import { formatDisplayTime, pluralUnit } from '../domain/medicineCatalog.js'
import { service } from '../services/api.js'
import { useApp } from '../state/AppState.jsx'

const statusOrder = ['due', 'upcoming', 'taken', 'skipped', 'unconfirmed']
const symbols = { due: '◷', upcoming: '○', taken: '✓', skipped: '×', unconfirmed: '?' }
function PatientCalendar() {
  const { today, locale, demo, dosesFor, dosesLoading, dosesError, now, t, data, run } = useApp()
  const [selected, setSelected] = useState(today)
  const [month, setMonth] = useState(() => parseDay(today))
  const [open, setOpen] = useState('')
  const [calendar, setCalendar] = useState(null)
  const [history, setHistory] = useState(null)
  const [retry, setRetry] = useState(0)
  const year = month.getFullYear()
  const index = month.getMonth()
  const offset = (new Date(year, index, 1).getDay() + 6) % 7
  const days = new Date(year, index + 1, 0).getDate()
  const monthKey = dateKey(new Date(year, index, 1))
  const patientId = data.patient?.id

  useEffect(() => {
    if (demo || !patientId) return
    const refreshHistory = () => setRetry(value => value + 1)
    window.addEventListener('focus', refreshHistory)
    return () => window.removeEventListener('focus', refreshHistory)
  }, [demo, patientId])

  useEffect(() => {
    if (demo || !patientId) return
    let active = true
    setCalendar(null)
    service.doseCalendar(patientId, year, index + 1).then(result => {
      if (active) setCalendar({ key: monthKey, days: Object.fromEntries(result.days.map(day => [day.date, day])) })
    }).catch(failure => { if (active) setCalendar({ key: monthKey, error: failure.message }) })
    return () => { active = false }
  }, [demo, patientId, year, index, monthKey, retry])

  useEffect(() => {
    if (demo || !patientId || selected === today) return
    let active = true
    setHistory(null)
    async function loadDay() {
      try {
        const records = []
        while (active) {
          const page = await service.doseHistory(patientId, selected, records.length)
          records.push(...page.doses)
          if (!page.doses.length || records.length >= page.total) break
        }
        if (active) setHistory({ day: selected, records })
      } catch (failure) { if (active) setHistory({ day: selected, error: failure.message }) }
    }
    loadDay()
    return () => { active = false }
  }, [demo, patientId, selected, today, retry])

  const selectedHistory = history?.day === selected ? history : null
  const monthCalendar = calendar?.key === monthKey ? calendar : null
  const doses = demo || selected === today ? dosesFor(selected).filter(dose => dose.status !== 'cancelled') :
    (selectedHistory?.records ?? []).filter(record => record.status !== 'cancelled')
      .map(record => mapBackendDose(record, now, data.medicines)).sort((a, b) => a.starts - b.starts)
  const detail = doses.find(dose => dose.id === open)
  const dayLoading = !demo && patientId && (selected === today ? dosesLoading : !selectedHistory)
  const loadError = !demo && ((selected === today ? dosesError : selectedHistory?.error) || monthCalendar?.error)

  function changeMonth(delta) {
    const next = new Date(year, index + delta, 1)
    setMonth(next)
    setSelected(dateKey(next))
  }
  function recorded() { setOpen(''); setRetry(value => value + 1) }
  return <div className="stack">
    {data.patient && <small>{data.patient.name}</small>}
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
          const counts = monthCalendar?.days?.[key]
          const statuses = demo || key === today
            ? statusOrder.filter(status => dosesFor(key).some(dose => dose.status === status))
            : statusOrder.filter(status => status === 'due' ? key < today && counts?.pending :
              status === 'upcoming' ? key > today && counts?.pending : counts?.[status])
          return <button type="button" key={key} aria-pressed={selected === key} aria-current={today === key ? 'date' : undefined}
            aria-label={[formatDate(day, locale), ...statuses.map(status => t(status[0].toUpperCase() + status.slice(1)))].join(', ')}
            className={'calendar-day ' + (statuses.length === 1 ? 'status-' + statuses[0] : '')}
            onClick={() => setSelected(key)}><span>{slot + 1}</span><span className="day-symbols" aria-hidden="true">{statuses.map(status => <span className={'status-' + status} key={status}>{symbols[status]}</span>)}</span></button>
        })}
      </div>
      <div className="actions calendar-legend">{statusOrder.map(status => <StatusChip key={status} status={status} />)}</div>
    </GlassCard>
    <GlassCard><h2>{formatDate(parseDay(selected), locale)}</h2>
      {dayLoading ? <p role="status">{t('Loading doses...')}</p> : doses.length ? doses.map(dose => <DoseRow key={dose.id} dose={{ ...dose, time: formatDisplayTime(dose.time) }} onClick={() => setOpen(dose.id)} />) :
        !loadError && <p>{t('No doses scheduled for this day')}</p>}
      {loadError && <><Notice>{t(loadError)}</Notice><Button variant="soft" onClick={async () => {
        if (selected === today) await run('refresh').catch(() => {})
        setRetry(value => value + 1)
      }}>{t('Retry')}</Button></>}
    </GlassCard>
    {detail && <Sheet centered title={t('Dose details')} onClose={() => setOpen('')}>
      <div className="media-row"><PhotoTile medicine={detail.medicine} /><div><strong>{detail.medicine.name}</strong><p>{label(detail.medicine)}</p></div><StatusChip status={detail.status} /></div>
      <p>{formatDisplayTime(detail.time)} · {detail.medicine.quantity} × {pluralUnit(detail.medicine.quantity, detail.medicine.form)}{detail.medicine.release ? ' · ' + detail.medicine.release : ''}</p>
      {data.session.role === 'patient' && <DoseActions dose={detail} onRecorded={recorded} />}
    </Sheet>}
  </div>
}

export default function Calendar() {
  const { data } = useApp()
  return <PatientCalendar key={data.patient?.id ?? data.session.id} />
}
