import React, { useEffect, useRef, useState } from 'react'
import { AlarmClock, Check, CircleHelp, Clock3, Pill, X } from 'lucide-react'
import { Link } from 'react-router-dom'
import { label, statuses } from '../domain/medication.js'
import { useApp } from '../state/AppState.jsx'

export function GlassCard({ children, className = '', ...props }) {
  return <section className={'glass card ' + className} {...props}>{children}</section>
}

export function Button({ children, to, variant = 'primary', className = '', ...props }) {
  const classes = 'button button-' + variant + ' ' + className
  if (to) return <Link to={to} className={classes} {...props}>{children}</Link>
  return <button type="button" className={classes} {...props}>{children}</button>
}

export function Sheet({ title, children, onClose, centered = false }) {
  const dialog = useRef(null)
  const { t } = useApp()
  useEffect(() => {
    const element = dialog.current
    element.showModal()
    return () => element.close()
  }, [])
  return <dialog ref={dialog} className={'glass sheet ' + (centered ? 'dialog-centered' : '')} aria-label={title}
    onCancel={event => { event.preventDefault(); onClose() }} onClick={event => { if (event.target === dialog.current) onClose() }}>
    <div className="sheet-inner">
      <header className="spread"><h2>{title}</h2><Button variant="soft" className="icon-button" aria-label={t('Close')} onClick={onClose}><X /></Button></header>
      {children}
    </div>
  </dialog>
}

const statusIcons = { upcoming: Clock3, due: AlarmClock, snoozed: AlarmClock, taken: Check, skipped: X, unconfirmed: CircleHelp, correct: Check, wrong: X, uncertain: CircleHelp }
export function StatusChip({ status, title }) {
  const { t } = useApp()
  const Icon = statusIcons[status] ?? CircleHelp
  return <span className={'status status-' + status}><Icon size={15} aria-hidden />{t(title ?? statuses[status] ?? status)}</span>
}

export function PhotoTile({ medicine, onError, onLoad }) {
  return <span className="photo-tile">{medicine.photo ? <img src={medicine.photo} alt={medicine.name + ' reference packaging'} referrerPolicy="no-referrer" onError={onError} onLoad={onLoad} /> : <Pill aria-hidden />}</span>
}

export function DoseRow({ dose, onClick }) {
  const content = <><time>{dose.time}</time><span><strong>{dose.medicine.name}</strong><small>{label(dose.medicine)}</small></span><StatusChip status={dose.status} /></>
  return onClick ? <button type="button" className="dose-row dose-button" onClick={onClick}>{content}</button> : <div className="dose-row">{content}</div>
}

export function Notice({ children }) {
  return children ? <p className="notice" role="status">{children}</p> : null
}

export function useAction() {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const locked = useRef(false)
  async function act(work) {
    if (locked.current) return
    locked.current = true
    setPending(true)
    setError('')
    try { return await work() }
    catch (failure) { setError(failure.message || 'Something went wrong. Please try again.') }
    finally { locked.current = false; setPending(false) }
  }
  return { act, pending, error, setError }
}

export function Confirm({ title, onClose, onConfirm, children }) {
  const { t } = useApp()
  const { act, pending, error } = useAction()
  return <Sheet centered title={title} onClose={() => { if (!pending) onClose() }}>
    {children && <p>{children}</p>}
    <Notice>{error}</Notice>
    <div className="actions"><Button variant="soft" disabled={pending} onClick={onClose}>{t('Cancel')}</Button>
      <Button disabled={pending} onClick={() => act(async () => { await onConfirm(); onClose() })}>{t('Confirm')}</Button></div>
  </Sheet>
}
