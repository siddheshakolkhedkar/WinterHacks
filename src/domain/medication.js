export const policy = Object.freeze({
  normal: { escalation: 30, stockDays: 1 },
  cold: { escalation: 15, stockDays: 3 },
  demo: { escalation: 2, stockDays: 3 },
})

export const statuses = {
  upcoming: 'Upcoming', due: 'Due', taken: 'Taken', skipped: 'Skipped', unconfirmed: 'Unconfirmed',
  correct: 'Correct', wrong: 'Wrong', uncertain: 'Not sure',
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
  return medicine.ingredients.map(({ name, strength, unit }) => [name, strength, unit].filter(Boolean).join(' ')).join(' + ')
}

export function stockDays(medicine) {
  return medicine.stock === '' || !medicine.times.length ? null : Math.floor(Number(medicine.stock) / (medicine.times.length * Number(medicine.quantity)))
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
