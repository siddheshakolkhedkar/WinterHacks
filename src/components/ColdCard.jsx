import React from 'react'
import { Snowflake } from 'lucide-react'
import { GlassCard } from './ui.jsx'
import { useApp } from '../state/AppState.jsx'

export function ColdCard() {
  const { mode, t, preferences, thresholds, data } = useApp()
  if (mode === 'normal') return null
  return <GlassCard className="cold-card">
    <h2><Snowflake size={21} />{t('Cold Wave Care')}</h2>
    <p>{mode === 'demo' || preferences.mode === 'cold' || preferences.cold_wave_source === 'simulation' ? t('Simulated cold wave') : data.patient?.city} · Family escalation after {thresholds.escalation} min</p>
    {preferences.stock && <p>Early stock warnings at {thresholds.stockDays} days remaining.</p>}
    {preferences.warm && <p>{t('Keep warm today.')}</p>}
  </GlassCard>
}
