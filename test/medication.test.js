import test from 'node:test'
import assert from 'node:assert/strict'
import { classifyLabel, getDoses, policy, stockDays } from '../src/domain/medication.js'
import { mockService } from '../src/services/mock.js'

const medicine = {
  id: 'sample', name: 'Sample', ingredients: [{ name: 'Ingredient', strength: '10', unit: 'mg' }],
  form: 'Tablet', release: 'Immediate release', start: '2026-12-10', times: ['08:00'], quantity: '2', stock: '9',
}

test('classifies complete, contradictory and incomplete label evidence', () => {
  assert.equal(classifyLabel(medicine, medicine), 'correct')
  assert.equal(classifyLabel(medicine, { ...medicine, release: 'Extended release' }), 'wrong')
  assert.equal(classifyLabel(medicine, { name: medicine.name }), 'uncertain')
  assert.equal(classifyLabel(medicine, { ...medicine, ingredients: [{ ...medicine.ingredients[0], strength: '10.0', unit: 'MG' }] }), 'correct')
  assert.equal(classifyLabel(medicine, { ...medicine, ingredients: [{ ...medicine.ingredients[0], strength: '20' }] }), 'wrong')
  assert.equal(classifyLabel(medicine, null), 'uncertain')
})

test('generates upcoming, due and unconfirmed-only dates and preserves records', () => {
  const now = new Date('2026-12-17T09:00:00')
  const [dose] = getDoses([medicine], {}, '2026-12-16', now)
  assert.equal(dose.status, 'unconfirmed')
  assert.equal(getDoses([medicine], {}, '2026-12-17', now)[0].status, 'due')
  assert.equal(getDoses([medicine], {}, '2026-12-18', now)[0].status, 'upcoming')
  assert.deepEqual(getDoses([medicine], {}, '2026-12-09', now), [])
  const record = { ...dose, status: 'taken' }
  const changed = { ...medicine, schedules: [{ day: medicine.start, times: medicine.times }, { day: '2026-12-17', times: ['12:00'] }, { day: '2026-12-18', times: [] }] }
  assert.deepEqual(getDoses([changed], { [dose.id]: record }, '2026-12-16', now), [record])
  assert.equal(getDoses([changed], {}, '2026-12-17', now)[0].time, '12:00')
  assert.deepEqual(getDoses([changed], {}, '2026-12-18', now), [])
})

test('shares Cold Wave thresholds and estimates stock from daily quantity', () => {
  assert.deepEqual(Object.values(policy).map(item => [item.escalation, item.stockDays]), [[30, 1], [15, 3], [2, 3]])
  assert.equal(stockDays(medicine), 4)
  assert.equal(stockDays({ ...medicine, stock: '' }), null)
  assert.equal(stockDays({ ...medicine, stock: null }), null)
})

test('redeems an invitation once and separates caregiver access on unlink', async t => {
  await mockService.authenticate({ role: 'caregiver', mode: 'register', name: 'Caregiver', email: 'care@example.test' })
  await mockService.mutate('patient', { name: 'Patient', language: 'mr', city: 'Pune' })
  await mockService.mutate('medicine', medicine)
  const invited = await mockService.mutate('invite')
  const [invite] = invited.invitations
  assert.equal((await mockService.invitation('unknown')).status, 'invalid')
  assert.equal((await mockService.invitation(invite.code)).status, 'valid')
  const clock = t.mock.method(Date, 'now', () => invite.expires)
  assert.equal((await mockService.invitation(invite.code)).status, 'expired')
  clock.mock.restore()
  const credentials = { email: 'invited@example.test', password: 'patient demo password', password_confirmation: 'patient demo password' }
  await assert.rejects(mockService.accept(invite.token, credentials), /Sign out/)
  await mockService.signOut()
  const linked = await mockService.accept(invite.token, credentials)
  assert.equal(linked.session.role, 'patient')
  assert.equal(linked.preferences.language, 'mr')
  assert.equal(linked.medicines.length, 1)
  await mockService.signOut()
  const loggedIn = await mockService.authenticate({ role: 'patient', mode: 'login', email: ' INVITED@example.test ' })
  assert.deepEqual(loggedIn.patient, linked.patient)
  assert.deepEqual(loggedIn.medicines, linked.medicines)
  assert.equal((await mockService.invitation(invite.token)).status, 'used')
  await assert.rejects(mockService.accept(invite.token))
  assert.equal((await mockService.mutate('unlink')).medicines.length, 1)
  const caregiver = await mockService.authenticate({ role: 'caregiver', mode: 'login', email: 'care@example.test' })
  assert.equal(caregiver.patient.unlinked, true)
  assert.deepEqual(caregiver.medicines, [])
})

test('sample scans leave doses unchanged and recording is idempotent', async () => {
  const original = await mockService.demo('patient')
  assert.equal((await mockService.scan({ medicine, sample: 'correct' })).status, 'correct')
  assert.equal((await mockService.scan({ medicine, image: 'sample' })).status, 'uncertain')
  assert.deepEqual((await mockService.load()).records, original.records)
  const dose = { id: 'today', medicine: original.medicines[0] }
  const first = await mockService.mutate('dose', { dose, status: 'taken' })
  const retry = await mockService.mutate('dose', { dose, status: 'skipped' })
  assert.equal(retry.records[dose.id].status, 'taken')
  assert.equal(retry.medicines[0].stock, first.medicines[0].stock)
})

test('mock sparse medicines stay unconfirmed and keep unknown stock after taking a dose', async () => {
  await mockService.demo('patient')
  const sparse = { ...medicine, stock: null, form: '', release: '',
    ingredients: [{ name: '', strength: '10', unit: '' }], identity_status: 'unconfirmed' }
  await mockService.mutate('medicine', sparse)
  assert.equal((await mockService.scan({ medicine: sparse, sample: 'correct' })).status, 'uncertain')
  const next = await mockService.mutate('dose', { dose: { id: 'sparse-dose', medicine: sparse }, status: 'taken' })
  assert.equal(next.medicines.find(item => item.id === sparse.id).stock, null)
})
