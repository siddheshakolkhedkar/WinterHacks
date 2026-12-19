import { mockService } from './mock.js'
import { isUuid, validateScanImage, verificationResult } from '../domain/scanner.js'

export const demo = import.meta.env?.VITE_DATA_MODE !== 'api'

export class ApiError extends Error {
  constructor(status, detail) {
    const common = {
      401: 'Please sign in and try again.',
      403: 'This action was denied. Reload the app and try again.',
      429: 'Too many attempts. Wait a few minutes and try again.',
      503: 'The service is unavailable. Please try again.',
    }
    super((status < 500 && typeof detail === 'string' && detail) ||
      common[status] || 'The service could not complete this request. Please try again.')
    this.status = status
    this.invitationStatus = detail?.status
  }
}

function csrfToken(cookies) {
  const values = Object.fromEntries(cookies.split(';').map(cookie => {
    const [name, ...value] = cookie.trim().split('=')
    return [name, value.join('=')]
  }))
  return values['__Host-medicine_csrf'] || values.medicine_csrf
}

export function createApiService({
  fetcher = (...args) => fetch(...args),
  cookies = () => document.cookie,
} = {}) {
  async function request(path, { method = 'GET', body, csrf = true, signal } = {}) {
    const headers = { Accept: 'application/json' }
    const multipart = body instanceof FormData
    if (body !== undefined && !multipart) headers['Content-Type'] = 'application/json'
    if (method !== 'GET' && csrf) {
      const token = csrfToken(cookies())
      if (token) headers['X-CSRF-Token'] = token
    }
    let response
    try {
      response = await fetcher('/api/v1' + path, {
        method, headers, mode: 'same-origin', credentials: 'same-origin', cache: 'no-store',
        ...(signal ? { signal } : {}),
        ...(body === undefined ? {} : { body: multipart ? body : JSON.stringify(body) }),
      })
    } catch {
      throw new Error('Could not reach the Medicine Assistant service. Check your connection and try again.')
    }
    if (response.status === 204) return undefined
    const result = await response.json().catch(() => null)
    if (!response.ok) throw new ApiError(response.status, result?.detail)
    if (result === null) throw new Error('The Medicine Assistant service returned an unexpected response.')
    return result
  }

  const profile = id => '/caregiver/patients/' + encodeURIComponent(id)
  const medicine = id => '/medicines/' + encodeURIComponent(id)
  const schedule = id => '/schedules/' + encodeURIComponent(id)
  const dose = id => '/doses/' + encodeURIComponent(id)
  async function scannerRequest(action, file, fields = {}) {
    const body = new FormData()
    body.set('file', validateScanImage(file))
    for (const [name, value] of Object.entries(fields)) body.set(name, value)
    try { return await request('/scanner/' + action, { method: 'POST', body }) }
    catch (error) {
      if (error.status === 502) error.message = 'The scanner could not read a usable label.'
      if (error.status === 504) error.message = 'The scanner timed out. Try again.'
      throw error
    }
  }
  const unavailable = async () => { throw new Error('This feature is currently available in demo mode only.') }
  return {
    load: patientId => request('/workspace' + (patientId ? '?' + new URLSearchParams({ patient_id: patientId }) : '')),
    authenticate: body => request('/sessions', { method: 'POST', body }),
    signOut: () => request('/sessions/sign-out', { method: 'POST', body: {} }),
    listPatients: () => request('/caregiver/patients'),
    savePatient: (body, id) => request(id ? profile(id) : '/caregiver/patients', { method: id ? 'PATCH' : 'POST', body }),
    createInvitation: id => request(profile(id) + '/invite', { method: 'POST' }),
    revokeInvitation: id => request('/caregiver/invitations/' + encodeURIComponent(id), { method: 'DELETE' }),
    invitation: token => request('/invitations/lookup', { method: 'POST', body: { token }, csrf: false }),
    accept: (token, credentials) => request('/invitations/accept', { method: 'POST', body: { ...credentials, token } }),
    setupCredentials: credentials => request('/auth/credentials', { method: 'POST', body: credentials }),
    unlink: id => request('/caregiver/links/' + encodeURIComponent(id), { method: 'DELETE' }),
    getMedicine: id => request(medicine(id)),
    createMedicine: body => request('/medicines', { method: 'POST', body }),
    editMedicine: (id, body) => request(medicine(id), { method: 'PATCH', body }),
    archiveMedicine: id => request(medicine(id), { method: 'DELETE' }),
    updateStock: (id, body) => request(medicine(id) + '/stock', { method: 'PATCH', body }),
    listMedicineImages: id => request(medicine(id) + '/images'),
    uploadMedicineImage: (id, file, { imageType, primary, confirmed }) => {
      const body = new FormData()
      body.set('file', file)
      body.set('image_type', imageType)
      body.set('confirm_reference', String(confirmed))
      body.set('is_primary', String(primary))
      return request(medicine(id) + '/images', { method: 'POST', body })
    },
    deleteMedicineImage: (id, imageId) => request(medicine(id) + '/images/' + encodeURIComponent(imageId), { method: 'DELETE' }),
    createSchedule: body => request('/schedules', { method: 'POST', body }),
    editSchedule: (id, body) => request(schedule(id), { method: 'PATCH', body }),
    archiveSchedule: id => request(schedule(id), { method: 'DELETE' }),
    todayDoses: patientId => request('/doses/today' + (patientId ? '?' + new URLSearchParams({ patient_id: patientId }) : '')),
    doseDetail: id => request(dose(id)),
    confirmDose: (id, body = {}) => request(dose(id) + '/confirm', { method: 'POST', body }),
    skipDose: (id, body = {}) => request(dose(id) + '/skip', { method: 'POST', body }),
    snoozeDose: (id, durationMinutes = 10) => request(dose(id) + '/snooze', { method: 'POST', body: { duration_minutes: durationMinutes } }),
    doseCalendar: (patientId, year, month) => request('/doses/calendar?' + new URLSearchParams({ patient_id: patientId, year, month })),
    doseHistory: (patientId, day, offset = 0) => request('/doses/history?' + new URLSearchParams({
      patient_id: patientId, start_date: day, end_date: day, limit: 500, offset,
    })),
    listNotifications: (offset = 0, { unreadOnly = false, signal } = {}) => request('/notifications?' + new URLSearchParams({
      limit: 50, offset, ...(unreadOnly ? { unread_only: true } : {}),
    }), { signal }),
    markNotificationRead: id => request('/notifications/' + encodeURIComponent(id) + '/read', { method: 'PATCH' }),
    setColdWave: (patientId, active) => request('/cold-wave/' + (active ? 'simulate' : 'deactivate') + '?' +
      new URLSearchParams({ patient_id: patientId }), { method: 'POST' }),
    pushPublicKey: () => request('/push/public-key'),
    subscribePush: body => request('/push/subscribe', { method: 'POST', body }),
    unsubscribePush: endpoint => request('/push/unsubscribe', { method: 'POST', body: { endpoint } }),
    mutate: unavailable,
    async scan({ file, target }) {
      const fields = Object.entries(target ?? {})
      if (fields.length !== 1 || !['medicine_id', 'dose_record_id'].includes(fields[0][0]) || !isUuid(fields[0][1])) {
        throw new Error('Choose a medicine or scheduled dose before scanning.')
      }
      return verificationResult(await scannerRequest('verify', file, target))
    },
    extract: async file => scannerRequest('extract', file),
  }
}

export const service = demo ? mockService : createApiService()
