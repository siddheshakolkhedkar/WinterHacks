import { classifyLabel, dateKey, getDoses, label } from '../domain/medication.js'

const empty = () => ({ session: null, patient: null, caregiver: null, medicines: [], records: {}, invitations: [], alerts: [], preferences: { language: 'en', mode: 'normal', warm: true, stock: true, speech: false, notifications: false } })
let workspace = empty()
let accounts = []
const id = () => crypto.randomUUID()
const snapshot = () => structuredClone(workspace)
const patientName = 'Meera'

function touch() {
  workspace.updated = new Date().toISOString()
  return snapshot()
}

export const mockService = {
  async load() { return snapshot() },
  async demo(role) {
    workspace = empty()
    const previous = new Date()
    previous.setDate(previous.getDate() - 15)
    const start = dateKey(previous)
    workspace.patient = { name: patientName, city: 'Pune', language: 'en', linked: true }
    workspace.caregiver = { name: 'Aarav' }
    workspace.session = { role, name: role === 'patient' ? patientName : 'Aarav', sample: true }
    const due = new Date()
    const minutes = due.getHours() * 60 + due.getMinutes()
    const time = value => String(Math.floor(value / 60)).padStart(2, '0') + ':' + String(value % 60).padStart(2, '0')
    const later = minutes < 1439 ? time(Math.min(minutes + 90, 1439)) : '13:00'
    workspace.medicines = [
      { id: 'sample-metformin', name: 'Metformin', ingredients: [{ name: 'Metformin', strength: '500', unit: 'mg' }], form: 'Tablet', release: 'Immediate release', times: [time(Math.max(0, minutes - 1)), later].sort(), quantity: '1', stock: '8', start, photo: '/icons/sample-pack.svg' },
      { id: 'sample-amlodipine', name: 'Amlodipine', ingredients: [{ name: 'Amlodipine', strength: '5', unit: 'mg' }], form: 'Tablet', release: 'Immediate release', times: ['08:00'], quantity: '1', stock: '3', start, photo: '' },
    ]
    for (let offset = 1; offset <= 12; offset++) {
      const day = new Date()
      day.setDate(day.getDate() - offset)
      for (const dose of getDoses(workspace.medicines, {}, dateKey(day))) {
        workspace.records[dose.id] = { ...dose, status: offset === 4 ? 'skipped' : offset === 2 ? 'unconfirmed' : 'taken' }
      }
    }
    return touch()
  },
  async authenticate({ role, mode, name, email }) {
    const normalized = email.trim().toLowerCase()
    let account = accounts.find(item => item.email === normalized)
    if (mode === 'register') {
      if (account) throw new Error('A demo account already uses this email in this tab.')
      const data = empty()
      account = { email: normalized, role, name, data }
      if (role === 'patient') data.patient = { name, city: '', language: 'en', linked: false }
      else data.caregiver = { name }
      accounts.push(account)
    }
    if (!account || account.role !== role) throw new Error('Create a demo account in this tab first, or open the sample dashboard.')
    workspace = account.data
    workspace.session = { role, name: account.name }
    return touch()
  },
  async signOut() {
    workspace.session = null
    return snapshot()
  },
  async savePatient(data) { return this.mutate('patient', data) },
  async createInvitation() {
    const updated = await this.mutate('invite', {})
    return { workspace: updated, invitation: updated.invitations.at(-1) }
  },
  async unlink() { return this.mutate('unlink', {}) },
  async invitation(token) {
    const invite = [...workspace.invitations, ...accounts.flatMap(account => account.data === workspace ? [] : account.data.invitations)]
      .find(item => item.token === token || item.code === token.toUpperCase())
    if (!invite) return { status: 'invalid' }
    if (invite.used) return { status: 'used' }
    if (invite.expires <= Date.now()) return { status: 'expired' }
    return { ...invite, status: 'valid' }
  },
  async accept(token, fields) {
    if (workspace.session) throw new Error('Sign out before joining as a new patient.')
    const email = fields?.email?.trim().toLowerCase()
    if (!email || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) throw new Error('Invalid email address.')
    if (!fields.password || fields.password.length < 12 || fields.password.length > 128) {
      throw new Error('Use a password of at least 12 characters.')
    }
    if (fields.password !== fields.password_confirmation) throw new Error('Passwords do not match.')
    const invite = await this.invitation(token)
    if (invite.status !== 'valid') throw new Error('This demo invitation is no longer available.')
    const invitedWorkspace = [workspace, ...accounts.map(account => account.data)].find(data => data.invitations.some(item => item.token === invite.token))
    const stored = invitedWorkspace.invitations.find(item => item.token === invite.token)
    if (stored.used || stored.expires <= Date.now()) throw new Error('This demo invitation is no longer available.')
    if (accounts.some(account => account.email === email)) throw new Error('An account already exists for this email.')
    workspace = invitedWorkspace
    stored.used = true
    workspace.patient.linked = true
    workspace.patient.unlinked = false
    workspace.session = { role: 'patient', name: workspace.patient.name }
    accounts.push({ email, role: 'patient', name: workspace.patient.name, data: workspace })
    workspace.preferences.language = workspace.patient.language
    return touch()
  },
  async mutate(action, data) {
    switch (action) {
      case 'patient':
        workspace.patient = { ...workspace.patient, ...data }
        break
      case 'preferences':
        Object.assign(workspace.preferences, data)
        break
      case 'unlink': {
        if (!workspace.patient?.linked) break
        const detached = { ...workspace, patient: { ...workspace.patient, linked: false, unlinked: true }, caregiver: null, invitations: [], alerts: [] }
        const caregiverView = { ...workspace, patient: { ...workspace.patient, linked: false, unlinked: true }, medicines: [], records: {}, alerts: [] }
        workspace.invitations.forEach(invite => { invite.used = true })
        accounts = accounts.map(account => account.data === workspace
          ? { ...account, data: account.role === 'caregiver' ? caregiverView : detached } : account)
        workspace = workspace.session.role === 'patient' ? detached : caregiverView
        break
      }
      case 'sample-role':
        if (!workspace.session?.sample) throw new Error('Open a sample workspace first.')
        workspace.session = { role: data.role, name: data.role === 'caregiver' ? workspace.caregiver?.name ?? 'Aarav' : workspace.patient.name, sample: true }
        break
      case 'invite': {
        workspace.invitations.forEach(invite => { invite.used = true })
        const token = id()
        workspace.invitations.push({
          token, code: token.slice(0, 8).toUpperCase(), caregiver: workspace.caregiver.name,
          expires: Date.now() + 24 * 60 * 60000,
        })
        break
      }
      case 'medicine': {
        const old = workspace.medicines.find(item => item.id === data.id)
        const { ingredients, name, form, release, photo, quantity, identity_status } = data
        const schedules = old?.schedules ?? (old ? [{ day: old.start, times: old.times, identity: old }] : [])
        const today = dateKey()
        const medicine = {
          ...data, id: data.id || id(), start: old?.start || today,
          schedules: [...schedules.filter(item => item.day < today), { day: today, times: data.times, identity: { ingredients, name, form, release, photo, quantity, identity_status } }],
        }
        workspace.medicines = [...workspace.medicines.filter(item => item.id !== medicine.id), medicine]
        break
      }
      case 'archive': {
        const medicine = workspace.medicines.find(item => item.id === data.id)
        const today = dateKey()
        const schedules = medicine.schedules ?? [{ day: medicine.start, times: medicine.times }]
        const doses = getDoses([medicine], workspace.records, today)
        for (const dose of doses.filter(item => item.status === 'due' || item.status === 'unconfirmed')) {
          workspace.records[dose.id] = { ...dose, status: 'unconfirmed' }
        }
        medicine.archived = true
        medicine.schedules = [...schedules.filter(item => item.day < today), { day: today, times: [] }]
        break
      }
      case 'dose': {
        const { dose, status } = data
        const existing = workspace.records[dose.id]
        if (['taken', 'skipped'].includes(existing?.status)) break
        if (status === 'snooze') {
          workspace.records[dose.id] = { ...dose, status: 'due', snoozedUntil: Date.now() + 5 * 60000 }
          break
        }
        workspace.records[dose.id] = { ...dose, status, snoozedUntil: null }
        const medicine = workspace.medicines.find(item => item.id === dose.medicine.id)
        if (status === 'taken' && medicine?.stock != null && medicine.stock !== '') medicine.stock = String(Math.max(0, Number(medicine.stock) - Number(dose.medicine.quantity)))
        break
      }
      case 'alert':
        if (!workspace.alerts.some(alert => alert.key === data.key)) workspace.alerts.unshift({ ...data, at: Date.now() })
        break
      default:
        throw new Error('Unknown demo action.')
    }
    return touch()
  },
  async scan({ medicine, sample }) {
    let detected = null
    if (sample === 'correct') detected = medicine
    if (sample === 'wrong') detected = { ...medicine, name: 'Different medicine' }
    if (sample === 'uncertain') detected = { name: medicine.name }
    return { status: medicine.identity_status === 'unconfirmed' ? 'uncertain' : classifyLabel(medicine, detected), detected: detected ? [detected.name, detected.ingredients && label(detected), detected.form, detected.release].filter(Boolean).join(' · ') : '', sample: Boolean(sample) }
  },
  async extract() {
    return { name: 'Sample medicine', ingredients: [{ name: 'Sample ingredient', strength: '10', unit: 'mg' }], form: 'Tablet', release: 'Immediate release' }
  },
}
