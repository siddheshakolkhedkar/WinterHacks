const caregiverTypes = new Set(['unconfirmed_dose_alert', 'low_stock_alert', 'winter_low_stock_alert', 'cold_wave_activated'])

export async function loadPatientAlerts(listNotifications, patientId, limit = 5) {
  const alerts = []
  let offset = 0
  while (alerts.length < limit) {
    const page = await listNotifications(offset)
    alerts.push(...page.notifications.filter(item =>
      item.context?.patient_id === patientId && caregiverTypes.has(item.type)))
    offset += page.notifications.length
    if (!page.notifications.length || offset >= page.total) break
  }
  return alerts.slice(0, limit)
}

export function coldWaveMode(preferences) {
  if (preferences.mode !== 'cold_wave') return 'normal'
  return preferences.cold_wave_source ?? 'active'
}

export function applyColdWaveStatus(preferences, status) {
  return {
    ...preferences,
    mode: status.active ? 'cold_wave' : 'normal',
    cold_wave_source: status.source,
    cold_wave_activated_at: status.activated_at,
    repeat_minutes: status.repeat_minutes,
    escalation_minutes: status.escalation_minutes,
    stock_warning_days: status.stock_warning_days,
  }
}
