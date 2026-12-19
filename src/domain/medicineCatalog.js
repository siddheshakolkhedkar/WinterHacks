const identityFields = ['brand_name', 'generic_label', 'composition_text', 'formulation', 'manufacturer']
const ingredientFields = ['name', 'salt', 'strength', 'unit', 'release_type']
const nullable = value => String(value ?? '').trim() || null

export const blankIngredient = () => Object.fromEntries(ingredientFields.map(key => [key, '']))

export function identityDraft(medicine) {
  const ingredients = medicine?.ingredients?.map(item =>
    Object.fromEntries(ingredientFields.map(key => [key, String(item[key] ?? '')]))) ?? []
  return {
    ...Object.fromEntries(identityFields.map(key => [key, medicine?.[key] ?? ''])),
    ingredients: ingredients.length ? ingredients : [blankIngredient()],
  }
}

export function hasManualIdentity(draft) {
  return Boolean((nullable(draft.brand_name) || nullable(draft.generic_label)) &&
    draft.ingredients.some(ingredient => nullable(ingredient.strength)))
}

export function identityPayload(draft, confirmed = false, requireMinimum = false) {
  const fields = Object.fromEntries(identityFields.map(key => [key, nullable(draft[key])]))
  fields.ingredients = draft.ingredients.map(ingredient =>
    Object.fromEntries(ingredientFields.map(key => [key, nullable(ingredient[key])])))
    .filter(ingredient => Object.values(ingredient).some(Boolean))
  if (requireMinimum && !hasManualIdentity(draft)) throw new Error('Enter a medicine name and strength.')
  if (!fields.brand_name && !fields.generic_label && !fields.composition_text &&
      !fields.ingredients.some(item => item.name || item.salt)) {
    throw new Error('Enter a medicine name, composition, or named ingredient.')
  }
  if (confirmed && (!(fields.brand_name || fields.generic_label) || !fields.formulation ||
      !fields.ingredients.length || fields.ingredients.some(item => !(item.name || item.salt) || !item.strength || !item.unit))) {
    throw new Error('To confirm the label, enter a medicine name, formulation, and each ingredient’s strength and unit.')
  }
  return { ...fields, ...(confirmed ? { confirm_identity: true } : {}) }
}

export function stockDraft(medicine) {
  return {
    stock_quantity: medicine?.stock_quantity ?? '',
    stock_unit: medicine?.stock_unit ?? '',
    low_stock_threshold: medicine?.low_stock_threshold ?? '',
  }
}

function decimal(value, minimumPositive = false) {
  const text = nullable(value)
  if (!text && !minimumPositive) return null
  if (!text || !/^\d{1,10}(?:\.\d{1,4})?$/.test(text) || (minimumPositive && Number(text) === 0)) {
    throw new Error(minimumPositive ? 'Enter a positive dose quantity with up to four decimal places.' :
      'Enter a nonnegative stock amount with up to four decimal places.')
  }
  return text
}

export function stockPayload(draft) {
  return {
    stock_quantity: decimal(draft.stock_quantity),
    stock_unit: nullable(draft.stock_unit),
    low_stock_threshold: decimal(draft.low_stock_threshold),
  }
}

export function scheduleDraft(schedule, today) {
  return {
    scheduled_time: schedule?.scheduled_time.slice(0, 5) ?? '08:00',
    dose_quantity: schedule?.dose_quantity ?? '1',
    dose_unit: schedule?.dose_unit ?? '',
    start_date: schedule?.start_date ?? today,
    end_date: schedule?.end_date ?? '',
    meal_instruction: schedule?.meal_instruction ?? '',
    instructions: schedule?.instructions ?? '',
  }
}

export function schedulePayload(draft) {
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(draft.scheduled_time) || !draft.start_date || !nullable(draft.dose_unit)) {
    throw new Error('Enter a daily time, dose unit and start date.')
  }
  if (draft.end_date && draft.end_date < draft.start_date) throw new Error('End date must be on or after the start date.')
  return {
    scheduled_time: draft.scheduled_time,
    dose_quantity: decimal(draft.dose_quantity, true),
    dose_unit: nullable(draft.dose_unit),
    start_date: draft.start_date,
    end_date: nullable(draft.end_date),
    meal_instruction: nullable(draft.meal_instruction),
    instructions: nullable(draft.instructions),
  }
}

export function signedPhotoExpiry(url) {
  try {
    const query = new URL(url).searchParams
    const date = query.get('X-Amz-Date')?.match(/^(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)Z$/)
    const seconds = Number(query.get('X-Amz-Expires'))
    return date && seconds > 0 ? Date.UTC(Number(date[1]), Number(date[2]) - 1, ...date.slice(3).map(Number)) + seconds * 1000 : null
  } catch {
    return null
  }
}
