import { mockService } from './mock.js'

const base = import.meta.env?.VITE_API_BASE_URL?.replace(/\/$/, '') || '/api/v1'
export const demo = import.meta.env?.VITE_DATA_MODE !== 'api'

async function request(path, body) {
  const response = await fetch(base + path, {
    credentials: 'same-origin',
    ...(body === undefined ? {} : {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  })
  if (!response.ok) throw new Error('The service could not complete this request. Please try again.')
  return response.json()
}

export const service = demo ? mockService : {
  load: () => request('/workspace'),
  demo: () => Promise.reject(new Error('Demo mode is disabled.')),
  authenticate: data => request('/sessions', data),
  signOut: () => request('/sessions/sign-out', {}),
  invitation: token => request('/invitations/lookup', { token }),
  accept: token => request('/invitations/accept', { token }),
  mutate: (action, data) => request('/workspace/actions', { action, data }),
  scan: data => request('/scanner/check', data),
  extract: data => request('/scanner/extract', data),
}
