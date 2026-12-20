import React from 'react'
import { Snowflake } from 'lucide-react'
import { Button, GlassCard, Notice, useAction } from './ui.jsx'
import { pluralUnit } from '../domain/medicineCatalog.js'
import { coldWaveMode } from '../domain/reminders.js'
import { useApp } from '../state/AppState.jsx'

export function ReminderPolicyDetails() {
  const { preferences, thresholds, t } = useApp()
  const repeatMin = preferences.repeat_minutes ?? 10
  const escMin = thresholds.escalation ?? 30
  const stockDays = thresholds.stockDays ?? 1
  return <>
    <p>{t('Repeat reminders after')} {repeatMin} {pluralUnit(repeatMin, t('minute'), t('minutes'))}</p>
    <p>{t('Notify family after')} {escMin} {pluralUnit(escMin, t('minute'), t('minutes'))}</p>
    {preferences.stock !== false && <p>{t('Warn when')} {stockDays} {pluralUnit(stockDays, t('day'), t('days'))} {t('of medicine remain')}</p>}
  </>
}

export function ColdCard({ alwaysShow = false }) {
  const { demo, mode, t, preferences, thresholds, data, run } = useApp()
  const { act, pending, error } = useAction()
  const isActive = mode !== 'normal'
  if (!alwaysShow && !isActive) return null

  const source = coldWaveMode(preferences)
  const patient = data.patient
  const role = data.session?.role
  const canManage = Boolean(patient && (role === 'patient' || patient.linked) && ['normal', 'simulation', 'manual'].includes(source))
  const isSimulated = demo ? (mode === 'demo' || preferences.mode === 'cold') : source === 'simulation'

  if (!alwaysShow) {
    return <GlassCard className="cold-card stack">
      <div className="spread">
        <h2><Snowflake size={20} />{t('Cold Wave Care is active')}</h2>
        {isSimulated && <span className="status status-snoozed">{t('Simulation active')}</span>}
      </div>
      <p>{t("You'll receive earlier reminders during cold weather.")}</p>
      {patient?.linked && <small>{t('Earlier family alerts are enabled according to your reminder policy.')}</small>}
    </GlassCard>
  }

  return <GlassCard className="cold-card stack">
    <div className="spread">
      <h2><Snowflake size={21} />{t('Cold Wave Care')}</h2>
      <span className={'status ' + (isActive ? 'status-upcoming' : 'status-unconfirmed')}>
        {t(isActive ? (isSimulated ? 'Simulation active' : 'Active') : 'Off')}
      </span>
    </div>
    <small>{t('Tightens reminder intervals and warns earlier when medicine supplies run low.')}</small>
    {demo ? <>
      <p>{isActive ? (isSimulated ? t('Simulated cold wave') : data.patient?.city) : t('Normal reminders')} · {t('Notify family after')} {thresholds.escalation} {pluralUnit(thresholds.escalation, t('minute'), t('minutes'))}</p>
      {preferences.stock && <p>{t('Warn when')} {thresholds.stockDays} {pluralUnit(thresholds.stockDays, t('day'), t('days'))} {t('of medicine remain')}</p>}
    </> : <ReminderPolicyDetails />}
    {canManage && <div className="actions">
      <Button variant={isActive ? 'soft' : 'primary'} disabled={pending} onClick={() => act(() => (
        demo ? run('mutate', 'preferences', { mode: isActive ? 'normal' : 'cold' }) : run('setColdWave', patient.id, !isActive)
      ))}>
        {t(isActive ? 'Deactivate' : 'Simulate cold wave')}
      </Button>
    </div>}
    {preferences.warm && isActive && <small>{t('Keep warm today.')}</small>}
    <Notice>{t(error)}</Notice>
  </GlassCard>
}
