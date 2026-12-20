export const policy = Object.freeze({
  normal: { escalation: 30, stockDays: 1 },
  cold: { escalation: 15, stockDays: 3 },
  demo: { escalation: 2, stockDays: 3 },
})

export const statuses = {
  upcoming: 'Upcoming', due: 'Due', taken: 'Taken', skipped: 'Skipped', unconfirmed: 'Unconfirmed', cancelled: 'Cancelled', snoozed: 'Snoozed',
  correct: 'Correct', wrong: 'Wrong', uncertain: 'Not sure',
}

export function formatIstTime(isoTimestamp) {
  return new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Kolkata',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(new Date(isoTimestamp))
}

export function istDateKey(date) {
  return new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Kolkata', dateStyle: 'short' }).format(date)
}

export function mapBackendDose(item, now = new Date(), medicines = []) {
  const snap = item.medicine_identity_snapshot ?? {}
  const starts = new Date(item.scheduled_at).getTime()
  let status = item.status
  if (item.status === 'pending') {
    status = now.getTime() < starts ? 'upcoming' : 'due'
  }
  const ingredients = Array.isArray(snap.ingredients) && snap.ingredients.length
    ? snap.ingredients
    : snap.composition_text
      ? [{ name: snap.composition_text }]
      : []
  const quantityNum = Number(item.dose_quantity)
  const catalog = medicines.find(medicine => medicine.id === item.medicine_id)
  return {
    id: item.id,
    doseRecordId: item.id,
    scheduleId: item.schedule_id,
    patientId: item.patient_id,
    day: item.local_date,
    time: formatIstTime(item.scheduled_at),
    starts,
    status,
    backendStatus: item.status,
    mealInstruction: snap.meal_instruction || null,
    instructions: snap.instructions || null,
    snoozedUntil: item.snoozed_until ? new Date(item.snoozed_until).getTime() : undefined,
    referenceImages: item.reference_images ?? [],
    medicine: {
      id: item.medicine_id,
      name: snap.brand_name || snap.generic_label || snap.composition_text || catalog?.name || 'Medicine',
      form: snap.formulation || item.dose_unit,
      release: [...new Set(ingredients.map(ingredient => ingredient.release_type).filter(Boolean))].join(' / '),
      quantity: Number.isFinite(quantityNum) ? quantityNum : item.dose_quantity,
      ingredients,
      photo: catalog?.photo ?? null,
    },
  }
}

export function dateKey(date = new Date()) {
  return [date.getFullYear(), String(date.getMonth() + 1).padStart(2, '0'), String(date.getDate()).padStart(2, '0')].join('-')
}

export function parseDay(day) {
  return new Date(day + 'T00:00:00')
}

export function formatDate(date, locale, options = { weekday: 'long', day: 'numeric', month: 'long' }) {
  return new Intl.DateTimeFormat(locale, options).format(date)
}

export function label(medicine) {
  const medName = String(medicine?.name ?? '').trim().toLowerCase()
  return (medicine?.ingredients ?? [])
    .map(({ name, strength, unit }) => {
      const ingName = String(name ?? '').trim()
      const showName = ingName && ingName.toLowerCase() !== medName ? ingName : ''
      return [showName, strength, unit].filter(Boolean).join(' ')
    })
    .filter(Boolean)
    .join(' + ')
}

export function stockDays(medicine) {
  return medicine.stock == null || medicine.stock === '' || !medicine.times.length ? null : Math.floor(Number(medicine.stock) / (medicine.times.length * Number(medicine.quantity)))
}

export function getDoses(medicines, records, day, now = new Date()) {
  const saved = Object.values(records).filter(record => record.day === day).map(record =>
    record.status === 'due' && day < dateKey(now) ? { ...record, status: 'unconfirmed' } : record)
  const doses = new Map(saved.map(dose => [dose.id, dose]))
  for (const medicine of medicines) {
    const schedules = medicine.schedules ?? [{ day: medicine.start, times: medicine.times }]
    const schedule = schedules.filter(item => item.day <= day).at(-1)
    for (const time of schedule?.times ?? []) {
      const id = [medicine.id, day, time].join('/')
      if (doses.has(id)) continue
      const starts = new Date(day + 'T' + time).getTime()
      const minutesLate = (now.getTime() - starts) / 60000
      const status = minutesLate < 0 ? 'upcoming' : day < dateKey(now) ? 'unconfirmed' : 'due'
      doses.set(id, { id, day, time, medicine: schedule.identity ? { ...medicine, ...schedule.identity } : medicine, starts, status })
    }
  }
  return [...doses.values()].sort((a, b) => a.time.localeCompare(b.time))
}

export function classifyLabel(expected, detected) {
  if (!detected) return 'uncertain'
  const normalize = value => String(value ?? '').trim().toLowerCase()
  function ingredientParts(item) {
    const strength = normalize(item.strength)
    const amount = /^\d+(?:\.\d+)?$/.test(strength) && Number.isFinite(Number(strength)) ? String(Number(strength)) : strength
    return [normalize(item.name), amount, normalize(item.unit)]
  }
  const fields = ['name', 'form', 'release']
  for (const field of fields) {
    if (normalize(detected[field]) && normalize(detected[field]) !== normalize(expected[field])) return 'wrong'
  }
  const expectedIngredients = expected.ingredients.map(ingredientParts)
  const actualIngredients = (detected.ingredients ?? []).map(ingredientParts)
  for (const ingredient of actualIngredients) {
    if (ingredient[0] && !expectedIngredients.some(item => ingredient.every((part, index) => !part || item[index] === part))) return 'wrong'
  }
  const matched = new Set(actualIngredients.filter(item => item.every(Boolean)).map(item => JSON.stringify(item)))
  return fields.every(field => normalize(detected[field]))
    && expectedIngredients.every(item => matched.has(JSON.stringify(item)))
    && actualIngredients.length === expectedIngredients.length ? 'correct' : 'uncertain'
}
