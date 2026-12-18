import { identityDraft } from './medicineCatalog.js'
import { label } from './medication.js'

export const scanImageTypes = 'image/jpeg,image/png,image/webp'
export const isUuid = value => typeof value === 'string' && /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(value)

export function validateScanImage(file) {
  if (!file?.size || file.size > 5 * 1024 * 1024 || !scanImageTypes.split(',').includes(file.type)) {
    throw new Error('Choose a JPEG, PNG or WebP photo up to 5 MB.')
  }
  return file
}

export function verificationTarget(dose, medicine) {
  if (isUuid(dose?.doseRecordId)) return { dose_record_id: dose.doseRecordId }
  const id = dose?.medicine?.id ?? medicine?.id
  return isUuid(id) ? { medicine_id: id } : null
}

export const scanOutcomes = {
  match: ['correct', 'Label match', 'The printed label details match. A label match cannot establish that a medicine is safe for you.'],
  mismatch: ['wrong', 'Label mismatch', 'The label contains details that conflict with the selected medicine.'],
  uncertain: ['uncertain', 'Not sure', 'The label could not be verified. Try a clear photo of the complete label or ask your caregiver for help.'],
}

export function verificationResult(response) {
  if (!Object.hasOwn(scanOutcomes, response?.status) || !Array.isArray(response.reasons) ||
      response.reasons.some(reason => typeof reason !== 'string')) {
    throw new Error('The scanner returned an unexpected result. Please try again.')
  }
  return response
}

export function reviewExtraction(draft, extracted) {
  const fields = identityDraft(extracted)
  const { ingredients, ...product } = fields
  const readable = !extracted?.ambiguous_composition && (Object.values(product).some(Boolean) ||
    ingredients.some(item => Object.values(item).some(Boolean)))
  return { draft: readable ? fields : draft, readable }
}

export function extractedLabel(identity) {
  if (!identity) return ''
  const ingredients = (identity.ingredients ?? []).map(item =>
    [item.name, item.salt, item.strength, item.unit, item.release_type].filter(Boolean).join(' ')).filter(Boolean).join(' + ')
  return [identity.brand_name, identity.generic_label, identity.formulation, ingredients, identity.manufacturer,
    identity.composition_text].filter(Boolean).filter((value, index, values) => values.indexOf(value) === index).join(' · ')
}

export function expectedLabel(medicine) {
  return [medicine.name, label(medicine), medicine.form, medicine.release].filter(Boolean).join(' · ')
}

const doseClock = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })

export function checkDose(record, medicines, now) {
  const starts = Date.parse(record.scheduled_at)
  if (!isUuid(record.id) || !Number.isFinite(starts) || record.status === 'cancelled') return null
  const snapshot = record.medicine_identity_snapshot ?? {}
  const catalog = medicines.find(medicine => medicine.id === record.medicine_id)
  const ingredients = Array.isArray(snapshot.ingredients) ? snapshot.ingredients : []
  return {
    id: record.id, doseRecordId: record.id, day: record.local_date, time: doseClock.format(starts), starts,
    status: record.status === 'pending' ? (starts > now ? 'upcoming' : 'due') : record.status,
    medicine: {
      id: record.medicine_id,
      name: snapshot.brand_name || snapshot.generic_label || snapshot.composition_text || catalog?.name || '',
      ingredients, form: snapshot.formulation || '', release: [...new Set(ingredients.map(item => item.release_type).filter(Boolean))].join(' / '),
    },
  }
}
