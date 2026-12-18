import test from 'node:test'
import assert from 'node:assert/strict'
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

test('reads SigV4 expiration in UTC and tolerates unsigned sources', () => {
  const url = 'https://example.test/reference.jpg?X-Amz-Date=20261218T142801Z&X-Amz-Expires=900'
  assert.equal(new Date(signedPhotoExpiry(url)).toISOString(), '2026-12-18T14:43:01.000Z')
  assert.equal(signedPhotoExpiry('https://example.test/reference.jpg'), null)
  assert.equal(signedPhotoExpiry(''), null)
})
