import React, { useEffect, useState } from 'react'
import { BellRing } from 'lucide-react'
import { loadPatientAlerts } from '../domain/reminders.js'
import { service } from '../services/api.js'
import { useApp } from '../state/AppState.jsx'
import { Button, GlassCard, Notice, useAction } from './ui.jsx'

export default function CaregiverAlerts({ patient }) {
  const { data, locale, run, t } = useApp()
  const [alerts, setAlerts] = useState(null)
  const [failure, setFailure] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [unreadOnly, setUnreadOnly] = useState(false)
  const { act, pending, error } = useAction()
  const patientId = patient?.linked ? patient.id : null

  useEffect(() => {
    if (!patientId) return
    let active = true
    let loading = false
    const controller = new AbortController()
    async function refresh() {
      if (loading || document.visibilityState === 'hidden') return
      loading = true
      try {
        const rows = await loadPatientAlerts(offset => service.listNotifications(offset, { unreadOnly, signal: controller.signal }), patientId)
        if (!active) return
        setAlerts(previous => rows.map(row => ({
          ...row, read_at: row.read_at ?? previous?.find(item => item.id === row.id)?.read_at,
        })))
        setFailure('')
      } catch (problem) {
        if (active) setFailure(problem.message)
      } finally {
        loading = false
      }
    }
    refresh()
    const timer = setInterval(refresh, 30000)
    window.addEventListener('focus', refresh)
    document.addEventListener('visibilitychange', refresh)
    return () => {
      active = false
      controller.abort()
      clearInterval(timer)
      window.removeEventListener('focus', refresh)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [patientId, attempt, unreadOnly])

  const visible = patientId ? (alerts ?? []).filter(alert => !unreadOnly || !alert.read_at) : []
  const stockAlerts = new Set(visible.filter(row => ['low_stock_alert', 'winter_low_stock_alert'].includes(row.type))
    .map(row => row.medicine_id))
  const estimates = unreadOnly ? [] : data.alerts.filter(row => row.kind === 'low_stock' && !stockAlerts.has(row.medicine_id))
  return <GlassCard className="stack">
    <div className="spread"><h2><BellRing size={20} />{t('Recent alerts')}</h2>
      {patient && <Button variant="soft" disabled={pending} onClick={() => act(async () => {
        try { await run('refresh') }
        finally { setAttempt(value => value + 1) }
      })}>{t('Refresh alerts')}</Button>}
    </div>
    {patientId && <label className="toggle"><input type="checkbox" checked={unreadOnly} disabled={pending} onChange={event => {
      setAlerts(null)
      setFailure('')
      setUnreadOnly(event.target.checked)
    }} />{t('Unread only')}</label>}
    <Notice>{t(error || failure)}</Notice>
    {patientId && alerts === null && !failure ? <p role="status">{t('Loading alerts…')}</p> :
      !visible.length && !estimates.length && !failure && <p>{t('No recent alerts.')}</p>}
    {estimates.map(alert => <p className="notice" key={alert.medicine_id}>
      {[alert.brand_name, t('Low stock'), `${alert.estimated_days_remaining} ${t('days remaining')}`].filter(Boolean).join(' · ')}
    </p>)}
    {visible.map(alert => <div className="alert-row stack" key={alert.id}>
      <div className="spread"><strong>{alert.title}</strong><small>{t(alert.read_at ? 'Read' : 'Unread')}</small></div>
      <p>{alert.message}</p>
      <div className="spread"><time dateTime={alert.created_at}>
        {new Date(alert.created_at).toLocaleString(locale, { dateStyle: 'medium', timeStyle: 'short' })}
      </time>
        {!alert.read_at && <Button variant="soft" disabled={pending} onClick={() => act(async () => {
          const response = await service.markNotificationRead(alert.id)
          setAlerts(items => items.map(item => item.id === alert.id ? response.notification : item))
          if (unreadOnly) setAttempt(value => value + 1)
        })}>{t('Mark as read')}</Button>}
      </div>
    </div>)}
  </GlassCard>
}
