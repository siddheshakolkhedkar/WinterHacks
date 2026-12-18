import React from 'react'
import { Snowflake } from 'lucide-react'
import { GlassCard } from './ui.jsx'
import { coldWaveMode } from '../domain/reminders.js'
import { useApp } from '../state/AppState.jsx'

export function ReminderPolicyDetails() {
  const { preferences, thresholds, t } = useApp()
  return <>
    <p>{t('Repeat reminder')} · {preferences.repeat_minutes} {t('min')}</p>
    <p>{t('Family escalation')} · {thresholds.escalation} {t('min')}</p>
    {preferences.stock && <p>{t('Early stock warnings')} · {thresholds.stockDays} {t('days remaining')}</p>}
  </>
}

export function ColdCard() {
  const { demo, mode, t, preferences, thresholds, data } = useApp()
  if (mode === 'normal') return null
  const source = coldWaveMode(preferences)
  return <GlassCard className="cold-card">
    <h2><Snowflake size={21} />{t('Cold Wave Care')}</h2>
    {demo ? <>
      <p>{mode === 'demo' || preferences.mode === 'cold' ? t('Simulated cold wave') : data.patient?.city} · Family escalation after {thresholds.escalation} min</p>
      {preferences.stock && <p>Early stock warnings at {thresholds.stockDays} days remaining.</p>}
    </> : <>
      <p>{[t(({ simulation: 'Simulated cold wave', weather: 'Weather-triggered', manual: 'Manually activated' })[source] ?? 'Cold Wave Care'), data.patient?.city].filter(Boolean).join(' · ')}</p>
      <ReminderPolicyDetails />
    </>}
    {preferences.warm && <p>{t('Keep warm today.')}</p>}
  </GlassCard>
}
