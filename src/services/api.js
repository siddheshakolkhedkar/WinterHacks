import { mockService } from './mock.js'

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
  async function request(path, { method = 'GET', body, csrf = true } = {}) {
    const headers = { Accept: 'application/json' }
    if (body !== undefined) headers['Content-Type'] = 'application/json'
    if (method !== 'GET' && csrf) {
      const token = csrfToken(cookies())
      if (token) headers['X-CSRF-Token'] = token
    }
    let response
    try {
      response = await fetcher('/api/v1' + path, {
        method, headers, mode: 'same-origin', credentials: 'same-origin', cache: 'no-store',
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      })
    } catch {
      throw new Error('Could not reach the Medicine Assistant service. Check your connection and try again.')
    }
    const result = await response.json().catch(() => null)
    if (!response.ok) throw new ApiError(response.status, result?.detail)
    if (result === null) throw new Error('The Medicine Assistant service returned an unexpected response.')
    return result
  }

  const profile = id => '/caregiver/patients/' + encodeURIComponent(id)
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
    accept: token => request('/invitations/accept', { method: 'POST', body: { token } }),
    unlink: id => request('/caregiver/links/' + encodeURIComponent(id), { method: 'DELETE' }),
    todayDoses: patientId => request('/doses/today' + (patientId ? '?' + new URLSearchParams({ patient_id: patientId }) : '')),
    doseDetail: doseId => request('/doses/' + encodeURIComponent(doseId)),
    confirmDose: (doseId, body = {}) => request('/doses/' + encodeURIComponent(doseId) + '/confirm', { method: 'POST', body }),
    skipDose: (doseId, body = {}) => request('/doses/' + encodeURIComponent(doseId) + '/skip', { method: 'POST', body }),
    snoozeDose: (doseId, durationMinutes = 10) => request('/doses/' + encodeURIComponent(doseId) + '/snooze', { method: 'POST', body: { duration_minutes: durationMinutes } }),
    mutate: unavailable,
    scan: unavailable,
    extract: unavailable,
  }
}

export const service = demo ? mockService : createApiService()
