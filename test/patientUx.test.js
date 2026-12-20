import assert from 'node:assert/strict'
import test from 'node:test'

import { label, mapBackendDose, statuses } from '../src/domain/medication.js'
import { verificationTarget } from '../src/domain/scanner.js'
import { translate } from '../src/i18n/index.js'
import { speak, stopSpeaking } from '../src/services/browser.js'
import '../public/sw-push.js'

const { parsePushPayload, resolveSafeTargetUrl } = globalThis.__swPushHelpers

test('patient reminder card states map backend doses accurately', () => {
  const now = new Date('2026-12-20T03:00:00Z') // 08:30 IST
  const dueDose = mapBackendDose({
    id: '11111111-1111-4111-8111-111111111111',
    schedule_id: '22222222-2222-4222-8222-222222222222',
    patient_id: '33333333-3333-4333-8333-333333333333',
    medicine_id: '44444444-4444-4444-8444-444444444444',
    scheduled_at: '2026-12-20T02:30:00Z',
    local_date: '2026-12-20',
    dose_quantity: '1.0000',
    dose_unit: 'tablet',
    status: 'pending',
    medicine_identity_snapshot: { brand_name: 'Metformin', formulation: 'Tablet' },
    reference_images: [],
  }, now)
  assert.equal(dueDose.status, 'due')
  assert.deepEqual(verificationTarget(dueDose, dueDose.medicine), { dose_record_id: '11111111-1111-4111-8111-111111111111' })

  const snoozedDose = mapBackendDose({
    id: '11111111-1111-4111-8111-111111111112',
    schedule_id: '22222222-2222-4222-8222-222222222222',
    patient_id: '33333333-3333-4333-8333-333333333333',
    medicine_id: '44444444-4444-4444-8444-444444444444',
    scheduled_at: '2026-12-20T02:30:00Z',
    local_date: '2026-12-20',
    dose_quantity: '1.0000',
    dose_unit: 'tablet',
    status: 'pending',
    snoozed_until: '2026-12-20T03:10:00Z',
    medicine_identity_snapshot: { brand_name: 'Metformin' },
    reference_images: [],
  }, now)
  assert.ok(snoozedDose.snoozedUntil > now.getTime())
  assert.equal(statuses.snoozed, 'Snoozed')
})

test('spoken reminder cancels overlapping playback cleanly', async () => {
  const originalWindow = globalThis.window
  let cancelled = false
  let spokenLang = ''
  globalThis.window = {
    speechSynthesis: {
      cancel: () => { cancelled = true },
      speak: utterance => { spokenLang = utterance.lang; utterance.onend?.() },
    },
    SpeechSynthesisUtterance: class { constructor(text) { this.text = text } },
  }
  try {
    await speak('Metformin, 1 tablet, 8:00 AM', 'hi')
    assert.equal(cancelled, true)
    assert.equal(spokenLang, 'hi-IN')
    stopSpeaking()
  } finally {
    globalThis.window = originalWindow
  }
})

test('notification click routing stays privacy-preserving and same-origin', () => {
  const parsed = parsePushPayload(JSON.stringify({
    title: 'Medicine reminder',
    body: 'Please open the app to check your scheduled medicine.',
    tag: 'dose-1',
    data: { url: '/#/patient' },
  }))
  assert.equal(parsed.data.url, '/#/patient')
  assert.equal(resolveSafeTargetUrl(parsed.data.url, 'https://winter-hacks.vercel.app'), 'https://winter-hacks.vercel.app/#/patient')
})

test('Hindi and Marathi translations cover patient UX labels', () => {
  assert.equal(translate('hi', 'Check my medicine'), 'मेरी दवा जाँचें')
  assert.equal(translate('mr', 'Check my medicine'), 'माझे औषध तपासा')
  assert.equal(translate('hi', "You're all caught up for today."), 'आज की सभी दवाइयाँ हो गई हैं।')
  assert.equal(translate('mr', 'Medicine label matches'), 'औषधाचे लेबल जुळते')
  assert.equal(translate('hi', 'Due now'), 'अभी देय')
  assert.equal(translate('mr', 'Due now'), 'आता देय')
  assert.equal(translate('hi', 'Demo'), 'डेमो')
})

test('label avoids repeating identical medicine and ingredient names', () => {
  assert.equal(
    label({
      name: 'Metformin',
      ingredients: [{ name: 'Metformin', strength: '500', unit: 'mg' }],
    }),
    '500 mg',
  )
  assert.equal(
    label({
      name: 'Dolo 650',
      ingredients: [{ name: 'Paracetamol', strength: '650', unit: 'mg' }],
    }),
    'Paracetamol 650 mg',
  )
})
