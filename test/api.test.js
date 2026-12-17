import test from 'node:test'
import assert from 'node:assert/strict'
import { createApiService } from '../src/services/api.js'

function harness(cookies = () => '', respond = () => Response.json({ session: null })) {
  const calls = []
  const service = createApiService({
    cookies,
    fetcher: async (path, options) => {
      calls.push({ path, ...options })
      return respond(path, options)
    },
  })
  return { service, calls }
}

test('restores a workspace with same-origin cookies and scopes patient selection by query', async () => {
  const { service, calls } = harness(() => { throw new Error('Reads do not need the CSRF cookie.') })
  await service.load()
  await service.load('patient-id')
  assert.deepEqual(calls.map(call => call.path), ['/api/v1/workspace', '/api/v1/workspace?patient_id=patient-id'])
  for (const call of calls) {
    assert.equal(call.method, 'GET')
    assert.equal(call.credentials, 'same-origin')
    assert.equal(call.mode, 'same-origin')
    assert.equal(call.cache, 'no-store')
  }
})

test('protected writes read only the current CSRF cookie and use the dedicated endpoints', async () => {
  let browserCookies = 'medicine_session=ignored; medicine_csrf=development'
  const { service, calls } = harness(() => browserCookies)
  const patient = { name: 'A fictional patient', city: 'Pune', language: 'mr' }
  await service.savePatient(patient)
  browserCookies = 'medicine_csrf=development; __Host-medicine_csrf=rotated'
  await service.savePatient({ city: 'Mumbai' }, 'patient-id')
  await service.revokeInvitation('invitation-id')
  await service.unlink('link-id')
  await service.signOut()
  assert.deepEqual(calls.map(({ path, method }) => [method, path]), [
    ['POST', '/api/v1/caregiver/patients'],
    ['PATCH', '/api/v1/caregiver/patients/patient-id'],
    ['DELETE', '/api/v1/caregiver/invitations/invitation-id'],
    ['DELETE', '/api/v1/caregiver/links/link-id'],
    ['POST', '/api/v1/sessions/sign-out'],
  ])
  assert.equal(calls[0].headers['X-CSRF-Token'], 'development')
  for (const call of calls.slice(1)) assert.equal(call.headers['X-CSRF-Token'], 'rotated')
  assert.equal(calls[0].headers.Authorization, undefined)
  assert.deepEqual(JSON.parse(calls[0].body), patient)
})

test('preserves one-time invitation data, leading zeroes and backend invitation status', async () => {
  const created = { invitation: { token: 'a-secret-link', code: '000123' }, workspace: { invitations: [{ id: 'invite' }] } }
  const { service, calls } = harness(() => 'medicine_csrf=test', path => {
    if (path.endsWith('/invite')) return Response.json(created, { status: 201 })
    if (path.endsWith('/lookup')) return Response.json({ status: 'invalid' })
    return Response.json({ detail: { status: 'used' } }, { status: 409 })
  })
  assert.deepEqual(await service.createInvitation('patient'), created)
  assert.deepEqual(await service.invitation('000123'), { status: 'invalid' })
  await assert.rejects(service.accept('000123'), { status: 409, invitationStatus: 'used' })
  assert.deepEqual(JSON.parse(calls[1].body), { token: '000123' })
  assert.equal(calls[1].headers['X-CSRF-Token'], undefined)
  assert.equal(calls[2].headers['X-CSRF-Token'], 'test')
})

test('surfaces authentication and network errors in API mode', async () => {
  const { service } = harness(() => '', () => Response.json({ detail: 'Invalid email, password, or role.' }, { status: 401 }))
  await assert.rejects(service.authenticate({ role: 'patient', mode: 'login' }),
    { status: 401, message: 'Invalid email, password, or role.' })
  const offline = createApiService({ fetcher: async () => { throw new TypeError('offline') } })
  await assert.rejects(offline.load(), /Could not reach/)
  const html = harness(() => '', () => new Response('<!doctype html>'))
  await assert.rejects(html.service.load(), /unexpected response/)
})
