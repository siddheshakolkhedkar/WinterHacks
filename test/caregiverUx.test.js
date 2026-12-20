import assert from 'node:assert/strict'
import test from 'node:test'

import {
  DOSE_UNITS, FORMULATIONS, STOCK_UNITS, STRENGTH_UNITS,
  estimateRemainingDays, formatDisplayTime, identityPayload, pluralUnit,
  validateMedicineStep1, validateMedicineStep2, validateMedicineStep3,
} from '../src/domain/medicineCatalog.js'
import { translate } from '../src/i18n/index.js'

test('3-step medicine wizard validation and multi-ingredient preservation', () => {
  assert.ok(STRENGTH_UNITS.includes('mg'))
  assert.ok(FORMULATIONS.includes('Tablet'))
  assert.ok(DOSE_UNITS.includes('tablet'))
  assert.ok(STOCK_UNITS.includes('tablet'))

  const errs1 = validateMedicineStep1({ brand_name: '', ingredients: [{ strength: '650', unit: '' }] })
  assert.equal(errs1.brand_name, 'Enter the medicine name.')
  assert.equal(errs1.unit, 'Choose a unit.')

  const aiErrs = validateMedicineStep1(
    { brand_name: 'Dolo 650', ingredients: [{ strength: '650', unit: 'mg' }] },
    { aiAssisted: true, verified: false },
  )
  assert.equal(aiErrs.verified, 'Confirm that you checked these details against the packaging.')

  const multiPayload = identityPayload({
    brand_name: 'Combiflam',
    formulation: 'Tablet',
    ingredients: [
      { name: 'Ibuprofen', strength: '400', unit: 'mg', salt: '', release_type: '' },
      { name: 'Paracetamol', strength: '325', unit: 'mg', salt: '', release_type: '' },
    ],
  }, true, true)
  assert.equal(multiPayload.ingredients.length, 2)
  assert.equal(multiPayload.confirm_identity, true)
})

test('step 2 schedule validation prevents duplicate times and invalid date ranges', () => {
  const dupErrs = validateMedicineStep2({
    times: ['08:00', '08:00'],
    dose_quantity: '1',
    dose_unit: 'tablet',
    start_date: '2026-12-20',
    end_date: '',
  })
  assert.equal(dupErrs.times, 'This time has already been added.')

  const dateErrs = validateMedicineStep2({
    times: ['08:00'],
    dose_quantity: '0.5',
    dose_unit: 'tablet',
    start_date: '2026-12-20',
    end_date: '2026-12-18',
  })
  assert.equal(dateErrs.end_date, 'End date must be on or after the start date.')
})

test('step 3 stock validation, unit formatting, and supply estimation', () => {
  const errs = validateMedicineStep3({ stock_quantity: '20', stock_unit: '', low_stock_threshold: '5' })
  assert.equal(errs.stock_unit, 'Choose a unit.')

  const days = estimateRemainingDays(
    { stock_quantity: '20', stock_unit: 'tablet' },
    { times: ['08:00', '20:00'], dose_quantity: '1', dose_unit: 'tablet' },
  )
  assert.equal(days, 10)

  const incompatible = estimateRemainingDays(
    { stock_quantity: '20', stock_unit: 'ml' },
    { times: ['08:00'], dose_quantity: '1', dose_unit: 'tablet' },
  )
  assert.equal(incompatible, null)

  assert.equal(pluralUnit(1, 'tablet'), 'tablet')
  assert.equal(pluralUnit(10, 'tablet'), 'tablets')
  assert.equal(pluralUnit(1, 'day', 'days'), 'day')
  assert.equal(pluralUnit(3, 'day', 'days'), 'days')
  assert.equal(formatDisplayTime('08:00'), '8:00 AM')
  assert.equal(formatDisplayTime('20:30'), '8:30 PM')
})

test('Hindi and Marathi localization covers caregiver UX strings', () => {
  assert.equal(translate('hi', 'Preferred language'), 'पसंदीदा भाषा')
  assert.equal(translate('mr', 'Preferred language'), 'पसंतीची भाषा')
  assert.equal(translate('hi', "You're all caught up."), 'सभी सूचनाएँ देख ली गई हैं।')
  assert.equal(translate('mr', 'Simulate cold wave'), 'थंडीची लाट सिम्युलेट करा')
})
