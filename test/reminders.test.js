import assert from 'node:assert/strict'
import test from 'node:test'
import { applyColdWaveStatus, coldWaveMode, loadPatientAlerts } from '../src/domain/reminders.js'
import { createApiService } from '../src/services/api.js'

test('caregiver alerts page by account recipient and only display the selected patient’s relevant notices', async () => {
  const context = { patient_id: 'selected' }
  const offsets = []
  const rows = [
    { id: 'other-patient', type: 'low_stock_alert', context: { patient_id: 'other' } },
    { id: 'routine-reminder', type: 'medication_reminder', context },
    { id: 'unconfirmed', type: 'unconfirmed_dose_alert', context, read_at: null },
    { id: 'winter-stock', type: 'winter_low_stock_alert', context, read_at: '2026-12-18T12:00:00Z' },
    { id: 'cold-wave', type: 'cold_wave_activated', context },
  ]
  const alerts = await loadPatientAlerts(async offset => {
    offsets.push(offset)
    return { notifications: rows.slice(offset, offset + 2), total: rows.length }
  }, 'selected')
  assert.deepEqual(offsets, [0, 2, 4])
  assert.deepEqual(alerts, rows.slice(2))
})

test('Cold Wave settings use the persisted source and server timings', () => {
  const saved = { mode: 'normal', language: 'mr', stock: true }
  const simulation = applyColdWaveStatus(saved, {
    active: true, source: 'simulation', repeat_minutes: 5, escalation_minutes: 15, stock_warning_days: 3,
  })
  assert.equal(coldWaveMode(simulation), 'simulation')
  assert.equal(coldWaveMode({ ...simulation, cold_wave_source: 'weather' }), 'weather')
  assert.equal(simulation.language, 'mr')
  assert.equal(simulation.repeat_minutes, 5)
  assert.equal(simulation.escalation_minutes, 15)
  assert.equal(simulation.stock_warning_days, 3)
  assert.equal(coldWaveMode(applyColdWaveStatus(simulation, { active: false, source: null })), 'normal')
})

test('read and Cold Wave mutations use same-origin CSRF-protected endpoints', async () => {
  const calls = []
  const api = createApiService({ cookies: () => 'medicine_csrf=fixture', fetcher: async (path, init) => {
    calls.push({ path, ...init }); return Response.json({})
  } })
  await api.listNotifications(50, { unreadOnly: true })
  await api.markNotificationRead('notice-id')
  await api.setColdWave('patient-id', true)
  await api.setColdWave('patient-id', false)
  assert.deepEqual(calls.map(({ method, path }) => [method, path]), [
    ['GET', '/api/v1/notifications?limit=50&offset=50&unread_only=true'],
    ['PATCH', '/api/v1/notifications/notice-id/read'],
    ['POST', '/api/v1/cold-wave/simulate?patient_id=patient-id'],
    ['POST', '/api/v1/cold-wave/deactivate?patient_id=patient-id'],
  ])
  for (const call of calls.slice(1)) {
    assert.equal(call.headers['X-CSRF-Token'], 'fixture')
    assert.equal(call.credentials, 'same-origin')
    assert.equal(call.body, undefined)
  }
})
