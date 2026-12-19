import test from 'node:test'
import assert from 'node:assert/strict'
import { reviewExtraction, verificationTarget } from '../src/domain/scanner.js'
import { mapBackendDose } from '../src/domain/medication.js'
import { identityDraft, identityPayload, scheduleDraft, schedulePayload, signedPhotoExpiry, stockPayload } from '../src/domain/medicineCatalog.js'

test('retains incomplete draft identity and requires complete label details for confirmation', () => {
  const draft = identityDraft({ brand_name: ' Box ' })
  assert.deepEqual(identityPayload(draft).ingredients, [])
  assert.throws(() => identityPayload(draft, true), /confirm the label/)
  draft.formulation = 'Tablet'
  draft.manufacturer = 'Maker'
  draft.ingredients = [{ name: 'Ingredient', salt: 'Salt', strength: '12.5', unit: 'mg', release_type: 'Immediate' }]
  assert.deepEqual(identityPayload(draft, true), {
    brand_name: 'Box', generic_label: null, composition_text: null, formulation: 'Tablet', manufacturer: 'Maker',
    ingredients: draft.ingredients, confirm_identity: true,
  })
})

test('preserves decimal stock and schedule quantities and validates dates', () => {
  assert.deepEqual(stockPayload({ stock_quantity: '0', low_stock_threshold: '1.2501', stock_unit: 'tablet' }),
    { stock_quantity: '0', low_stock_threshold: '1.2501', stock_unit: 'tablet' })
  assert.throws(() => stockPayload({ stock_quantity: '-1' }), /nonnegative/)
  const draft = { ...scheduleDraft(null, '2026-12-20'), dose_unit: 'tablet', dose_quantity: '0.125' }
  assert.equal(schedulePayload(draft).dose_quantity, '0.125')
  assert.throws(() => schedulePayload({ ...draft, dose_quantity: '0' }), /positive/)
  assert.throws(() => schedulePayload({ ...draft, end_date: '2026-12-19' }), /End date/)
})

test('manual name and strength can be saved without scanner confirmation or stock data', () => {
  const draft = identityDraft({ brand_name: 'Box', ingredients: [{ strength: '12 mg' }] })
  const payload = identityPayload(draft, false, true)
  assert.equal(payload.brand_name, 'Box')
  assert.equal(payload.ingredients[0].strength, '12 mg')
  assert.equal(payload.ingredients[0].name, null)
  assert.equal(payload.ingredients[0].unit, null)
  assert.equal(payload.confirm_identity, undefined)
  assert.throws(() => identityPayload(draft, true, true), /confirm the label/)
  assert.throws(() => identityPayload(identityDraft({ brand_name: 'Box' }), false, true), /name and strength/)
  assert.throws(() => identityPayload({ ...draft, brand_name: '' }, false, true), /name and strength/)
  assert.equal(stockPayload({ stock_quantity: '' }).stock_quantity, null)
  assert.equal(stockPayload({ stock_quantity: '0' }).stock_quantity, '0')
})

test('reads SigV4 expiration in UTC and tolerates unsigned sources', () => {
  const url = 'https://example.test/reference.jpg?X-Amz-Date=20261218T142801Z&X-Amz-Expires=900'
  assert.equal(new Date(signedPhotoExpiry(url)).toISOString(), '2026-12-18T14:43:01.000Z')
  assert.equal(signedPhotoExpiry('https://example.test/reference.jpg'), null)
  assert.equal(signedPhotoExpiry(''), null)
})
test('scanner prefills all editable identity fields without sending evidence back as identity', () => {
  const draft = identityDraft({ brand_name: 'Manual brand' })
  const extracted = {
    brand_name: 'Fictional', generic_label: 'Example', composition_text: 'Example 10 mg', formulation: 'Tablet',
    manufacturer: null, evidence: { brand_name: 'Fictional' },
    ingredients: [{ name: 'Example', salt: 'Sodium', strength: '10', unit: 'mg', release_type: 'IR', evidence: { name: 'Example' } }],
  }
  const reviewed = reviewExtraction(draft, extracted)
  assert.equal(reviewed.readable, true)
  assert.equal(reviewed.draft.manufacturer, '')
  reviewed.draft.ingredients[0].strength = '12'
  const payload = identityPayload(reviewed.draft, true)
  assert.deepEqual(payload, {
    brand_name: 'Fictional', generic_label: 'Example', composition_text: 'Example 10 mg', formulation: 'Tablet', manufacturer: null,
    ingredients: [{ name: 'Example', salt: 'Sodium', strength: '12', unit: 'mg', release_type: 'IR' }], confirm_identity: true,
  })
  assert.deepEqual(reviewExtraction(draft, { brand_name: null }), { draft, readable: false })
  assert.deepEqual(reviewExtraction(draft, { ...extracted, ambiguous_composition: true }), { draft, readable: false })
})

test('scheduled scanner selections prefer the dose UUID and show the historic identity snapshot', () => {
  const id = '00000000-0000-4000-8000-000000000001'
  const medicineId = '00000000-0000-4000-8000-000000000002'
  const medicine = { id: medicineId, name: 'Catalog name' }
  const dose = mapBackendDose({ id, scheduled_at: '2027-01-01T02:30:00Z', local_date: '2027-01-01', medicine_id: medicineId,
    medicine_identity_snapshot: { brand_name: 'Snapshot name', ingredients: [{ name: 'Fixture', release_type: 'IR' }] }, status: 'pending',
  }, new Date('2027-01-01T02:31:00Z'), [medicine])
  assert.equal(dose.time, '08:00')
  assert.equal(dose.status, 'due')
  assert.equal(dose.medicine.name, 'Snapshot name')
  assert.deepEqual(verificationTarget(dose, medicine), { dose_record_id: id })
  assert.deepEqual(verificationTarget(null, medicine), { medicine_id: medicineId })
  assert.equal(verificationTarget(null, { id: 'local-medicine-id' }), null)
})
