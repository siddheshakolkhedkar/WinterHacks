import assert from 'node:assert/strict'
import test from 'node:test'

import {
  getNotificationPermission,
  isPushSupported,
  subscribeToPush,
  syncPushSubscription,
  unsubscribeFromPush,
} from '../src/services/pushNotifications.js'
import '../public/sw-push.js'

const { parsePushPayload, resolveSafeTargetUrl } = globalThis.__swPushHelpers

test('push support and permission helpers handle unsupported and denied browsers', async () => {
  assert.equal(isPushSupported({}), false)
  assert.equal(getNotificationPermission({}), 'unsupported')

  const deniedEnv = { Notification: { permission: 'denied', requestPermission: async () => 'denied' }, PushManager: {} }
  const res = await subscribeToPush({ env: deniedEnv, nav: { serviceWorker: {} } })
  assert.equal(res.status, 'denied')
})

test('subscribeToPush and unsubscribeFromPush send CSRF header and handle missing VAPID', async () => {
  const originalNavigator = globalThis.navigator
  Object.defineProperty(globalThis, 'navigator', {
    value: {
      serviceWorker: {
        ready: Promise.resolve({
          pushManager: {
            getSubscription: async () => null,
            subscribe: async () => ({
              toJSON: () => ({ endpoint: 'https://fcm.googleapis.com/fcm/send/abc', keys: { p256dh: 'k1', auth: 'k2' } }),
              unsubscribe: async () => true,
            }),
          },
        }),
      },
    },
    configurable: true,
  })

  try {
    const calls = []
    const env = { Notification: { permission: 'granted', requestPermission: async () => 'granted' }, PushManager: {} }
    const cookies = () => '__Host-medicine_csrf=csrf-token-123'

    const unconfRes = await subscribeToPush({
      env,
      cookies,
      fetcher: async (url, init) => {
        calls.push({ url, init })
        return { ok: true, json: async () => ({ configured: false, public_key: null }) }
      },
    })
    assert.equal(unconfRes.status, 'unconfigured')

    // Valid subscription + unsubscribe
    const pubKey = 'BMJZ9ue_xAD9' + 'A'.repeat(75)
    const subCalls = []
    const subRes = await subscribeToPush({
      env,
      cookies,
      fetcher: async (url, init) => {
        subCalls.push({ url, init })
        if (url === '/api/v1/push/public-key') {
          return { ok: true, json: async () => ({ configured: true, public_key: pubKey }) }
        }
        return { ok: true, json: async () => ({ id: '1', endpoint: 'https://fcm.googleapis.com/fcm/send/abc', is_active: true }) }
      },
    })
    assert.equal(subRes.status, 'subscribed')
    assert.equal(subCalls[1].init.headers['X-CSRF-Token'], 'csrf-token-123')

    const syncRes = await syncPushSubscription({ env, cookies, fetcher: async () => ({ ok: true, json: async () => ({}) }) })
    assert.equal(syncRes.status, 'none')

    const unsubRes = await unsubscribeFromPush({ cookies, fetcher: async () => ({ ok: true, json: async () => ({}) }) })
    assert.equal(unsubRes.status, 'none')
  } finally {
    Object.defineProperty(globalThis, 'navigator', { value: originalNavigator, configurable: true })
  }
})

test('service worker payload parsing and notification click target stay privacy-preserving and same-origin', () => {
  const fallback = parsePushPayload('not-json')
  assert.equal(fallback.title, 'Medicine reminder')
  assert.equal(fallback.data.url, '/#/patient')

  const malicious = parsePushPayload(JSON.stringify({
    title: 'Family care update',
    body: 'A scheduled medicine has not been confirmed yet.',
    tag: 'dose-1',
    data: { url: 'https://evil.example/steal' },
  }))
  assert.equal(malicious.data.url, '/#/patient')
  assert.equal(resolveSafeTargetUrl('https://evil.example/steal', 'https://app.example'), 'https://app.example/#/patient')
  assert.equal(resolveSafeTargetUrl('/#/caregiver', 'https://app.example'), 'https://app.example/#/caregiver')
})

test('a failed server subscription removes the newly created browser subscription', async () => {
  let removed = false
  const env = { Notification: { permission: 'granted' }, PushManager: {} }
  const nav = { serviceWorker: { getRegistration: async () => ({ active: {}, pushManager: {
    getSubscription: async () => null,
    subscribe: async () => ({
      toJSON: () => ({ endpoint: 'https://fcm.googleapis.com/fcm/send/test', keys: { p256dh: 'x', auth: 'y' } }),
      unsubscribe: async () => { removed = true },
    }),
  } }) } }
  await assert.rejects(subscribeToPush({ env, nav, cookies: () => '', fetcher: async path =>
    path.endsWith('/public-key') ? Response.json({ configured: true, public_key: 'AA' }) : Response.json({}, { status: 503 }),
  }), { status: 503 })
  assert.equal(removed, true)
})

test('background push synchronization never asks for notification permission', async () => {
  const env = { Notification: { permission: 'default', requestPermission: () => assert.fail('Unexpected prompt') }, PushManager: {} }
  const nav = { serviceWorker: {} }
  assert.deepEqual(await syncPushSubscription({ env, nav, fetcher: () => assert.fail('Unexpected request') }), { status: 'skipped' })
})

test('syncPushSubscription renews stale subscription when VAPID key changes', async () => {
  const pubKey = 'BMJZ9ue_xAD9' + 'A'.repeat(75)
  const staleKey = new Uint8Array(65).fill(9).buffer
  let unsubscribed = false
  let resubscribed = false
  const nav = {
    serviceWorker: {
      getRegistration: async () => ({
        active: true,
        pushManager: {
          getSubscription: async () => ({
            options: { applicationServerKey: staleKey },
            unsubscribe: async () => { unsubscribed = true; return true },
            toJSON: () => ({ endpoint: 'https://fcm.googleapis.com/fcm/send/old', keys: { p256dh: 'old', auth: 'old' } }),
          }),
          subscribe: async () => {
            resubscribed = true
            return {
              toJSON: () => ({ endpoint: 'https://fcm.googleapis.com/fcm/send/fresh', keys: { p256dh: 'new', auth: 'new' } }),
            }
          },
        },
      }),
    },
  }
  const calls = []
  const fetcher = async (url, init) => {
    calls.push({ url, init })
    if (url.endsWith('/push/public-key')) {
      return Response.json({ configured: true, public_key: pubKey })
    }
    return Response.json({ id: '1', endpoint: 'https://fcm.googleapis.com/fcm/send/fresh', is_active: true })
  }
  const res = await syncPushSubscription({
    env: { Notification: { permission: 'granted' }, PushManager: {} },
    nav,
    cookies: () => '__Host-medicine_csrf=tok',
    fetcher,
  })
  assert.equal(res.status, 'synced')
  assert.equal(unsubscribed, true)
  assert.equal(resubscribed, true)
  assert.equal(JSON.parse(calls[1].init.body).endpoint, 'https://fcm.googleapis.com/fcm/send/fresh')
})
