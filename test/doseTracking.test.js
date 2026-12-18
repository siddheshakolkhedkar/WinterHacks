import assert from 'node:assert/strict'
import test from 'node:test'

import { mapBackendDose, statuses } from '../src/domain/medication.js'
import { translate } from '../src/i18n/index.js'
import { createApiService } from '../src/services/api.js'
import { mockService } from '../src/services/mock.js'

function harness(cookies = () => '__Host-medicine_csrf=csrf-tok', respond = () => Response.json({})) {
  const calls = []
  const service = createApiService({
    cookies,
    fetcher: async (path, options) => {
      calls.push({ path, ...options })
      return respond(path, options)
    },
  })
  return { service, calls }
}

test('dose API methods call exact backend endpoints with CSRF and never fall back to mock', async () => {
  const sampleDose = {
    id: 'dose-uuid-1',
    schedule_id: 'sched-uuid-1',
    patient_id: 'pat-uuid-1',
    medicine_id: 'med-uuid-1',
    scheduled_at: '2026-12-18T02:30:00Z',
    local_date: '2026-12-18',
    dose_quantity: '1.0000',
    dose_unit: 'tablet',
    status: 'pending',
    care_mode: 'normal',
    medicine_identity_snapshot: { brand_name: 'Metformin', ingredients: [{ name: 'Metformin', strength: 500, unit: 'mg' }], formulation: 'Tablet' },
    reference_images: [],
  }

  const { service, calls } = harness(() => '__Host-medicine_csrf=csrf-tok', path => {
    if (path.startsWith('/api/v1/doses/today')) return Response.json({ patient_id: 'pat-uuid-1', local_date: '2026-12-18', doses: [sampleDose] })
    if (path.endsWith('/confirm')) return Response.json({ dose: { ...sampleDose, status: 'taken' }, idempotent: false, stock_update: { status: 'deducted', remaining_stock: '9.0000' } })
    if (path.endsWith('/skip')) return Response.json({ dose: { ...sampleDose, status: 'skipped' }, idempotent: false })
    if (path.endsWith('/snooze')) return Response.json({ dose: { ...sampleDose, status: 'pending', repeat_reminder_due_at: '2026-12-18T02:40:00Z' }, idempotent: false })
    return Response.json(sampleDose)
  })

  const todayRes = await service.todayDoses('pat-uuid-1')
  assert.equal(todayRes.doses[0].id, 'dose-uuid-1')
  await service.doseDetail('dose-uuid-1')
  const confRes = await service.confirmDose('dose-uuid-1', {})
  assert.equal(confRes.dose.status, 'taken')
  assert.equal(confRes.stock_update.status, 'deducted')
  await service.skipDose('dose-uuid-1', {})
  await service.snoozeDose('dose-uuid-1', 10)

  assert.deepEqual(calls.map(({ method, path }) => [method, path]), [
    ['GET', '/api/v1/doses/today?patient_id=pat-uuid-1'],
    ['GET', '/api/v1/doses/dose-uuid-1'],
    ['POST', '/api/v1/doses/dose-uuid-1/confirm'],
    ['POST', '/api/v1/doses/dose-uuid-1/skip'],
    ['POST', '/api/v1/doses/dose-uuid-1/snooze'],
  ])
  for (const postCall of calls.slice(2)) {
    assert.equal(postCall.headers['X-CSRF-Token'], 'csrf-tok')
    assert.equal(postCall.credentials, 'same-origin')
  }
  assert.deepEqual(JSON.parse(calls[4].body), { duration_minutes: 10 })
})

test('failed dose mutations and expired sessions reject cleanly without mock fallback', async () => {
  const expired = harness(() => '__Host-medicine_csrf=tok', () => Response.json({ detail: 'Sign in required.' }, { status: 401 }))
  await assert.rejects(expired.service.todayDoses(), { status: 401, message: 'Sign in required.' })

  const caregiverRejected = harness(() => '__Host-medicine_csrf=tok', () => Response.json({ detail: 'Only the owning patient can update dose status.' }, { status: 403 }))
  await assert.rejects(caregiverRejected.service.confirmDose('dose-1', {}), { status: 403 })
})

test('calendar and day history are scoped to the backend patient UUID', async () => {
  const { service, calls } = harness()
  const patient = '00000000-0000-4000-8000-000000000001'
  await service.doseCalendar(patient, 2026, 12)
  await service.doseHistory(patient, '2026-12-17', 500)
  assert.deepEqual(calls.map(({ path, method }) => [path, method]), [
    [`/api/v1/doses/calendar?patient_id=${patient}&year=2026&month=12`, 'GET'],
    [`/api/v1/doses/history?patient_id=${patient}&start_date=2026-12-17&end_date=2026-12-17&limit=500&offset=500`, 'GET'],
  ])
})

test('mapBackendDose preserves authoritative IDs, IST times, unconfirmed, and cancelled statuses', () => {
  const now = new Date('2026-12-18T03:00:00Z') // 08:30 IST
  const due = mapBackendDose({
    id: 'id-due',
    schedule_id: 's1',
    patient_id: 'p1',
    medicine_id: 'm1',
    scheduled_at: '2026-12-18T02:30:00Z', // 08:00 IST
    local_date: '2026-12-18',
    dose_quantity: '1.5000',
    dose_unit: 'tablet',
    status: 'pending',
    repeat_reminder_due_at: '2026-12-18T02:40:00Z',
    medicine_identity_snapshot: { brand_name: 'Dolo 650', formulation: 'Tablet', ingredients: [{ name: 'Paracetamol', strength: 650, unit: 'mg' }] },
    reference_images: [],
  }, now)
  assert.equal(due.id, 'id-due')
  assert.equal(due.doseRecordId, due.id)
  assert.equal(due.snoozedUntil, undefined)
  assert.equal(due.time, '08:00')
  assert.equal(due.status, 'due')
  assert.equal(due.medicine.quantity, 1.5)

  const upcoming = mapBackendDose({
    id: 'id-up',
    schedule_id: 's2',
    patient_id: 'p1',
    medicine_id: 'm1',
    scheduled_at: '2026-12-18T06:30:00Z', // 12:00 IST
    local_date: '2026-12-18',
    dose_quantity: '1.0000',
    dose_unit: 'tablet',
    status: 'pending',
    medicine_identity_snapshot: { generic_label: 'Metformin' },
    reference_images: [],
  }, now)
  assert.equal(upcoming.time, '12:00')
  assert.equal(upcoming.status, 'upcoming')

  const cancelled = mapBackendDose({
    id: 'id-can',
    schedule_id: 's3',
    patient_id: 'p1',
    medicine_id: null,
    scheduled_at: '2026-12-18T02:30:00Z',
    local_date: '2026-12-18',
    dose_quantity: '1.0000',
    dose_unit: 'tablet',
    status: 'cancelled',
    medicine_identity_snapshot: { brand_name: 'Old Med' },
    reference_images: [],
  }, now)
  assert.equal(cancelled.status, 'cancelled')
  assert.equal(statuses.unconfirmed, 'Unconfirmed')
})

test('mock mode and localization remain intact', async () => {
  const ws = await mockService.load()
  assert.equal(ws.session, null)
  assert.equal(translate('hi', 'All doses completed'), 'आज की सभी खुराकें पूरी हुईं')
  assert.equal(translate('mr', 'Snoozed until'), 'पुढे ढकलले')
})
