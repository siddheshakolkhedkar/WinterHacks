import { createApiService } from './api.js'

export function urlBase64ToUint8Array(base64String) {
  const padding = '='.repeat((4 - (base64String.length % 4)) % 4)
  const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/')
  const rawData = atob(base64)
  const output = new Uint8Array(rawData.length)
  for (let i = 0; i < rawData.length; i += 1) {
    output[i] = rawData.charCodeAt(i)
  }
  return output
}

export function isPushSupported(
  env = typeof window !== 'undefined' ? window : {},
  nav = typeof navigator !== 'undefined' ? navigator : null,
) {
  return Boolean(
    env
    && 'Notification' in env
    && nav
    && 'serviceWorker' in nav
    && 'PushManager' in env,
  )
}

export function getNotificationPermission(env = typeof window !== 'undefined' ? window : {}) {
  if (!env || !('Notification' in env)) return 'unsupported'
  return env.Notification.permission
}

export async function getCurrentSubscription(nav = typeof navigator !== 'undefined' ? navigator : null) {
  const registration = await pushRegistration(nav)
  return registration?.pushManager?.getSubscription() ?? null
}

async function pushRegistration(nav) {
  const worker = nav?.serviceWorker
  if (!worker) return null
  if (!worker.getRegistration) return worker.ready
  const registration = await worker.getRegistration()
  if (registration?.active) return registration
  if (registration && worker.ready) return worker.ready
  return null
}

function sameApplicationServerKey(subscription, publicKey) {
  const existing = subscription?.options?.applicationServerKey
  if (!existing) return true
  const existingBytes = new Uint8Array(existing)
  const expectedBytes = urlBase64ToUint8Array(publicKey)
  if (existingBytes.length !== expectedBytes.length) return false
  for (let i = 0; i < existingBytes.length; i += 1) {
    if (existingBytes[i] !== expectedBytes[i]) return false
  }
  return true
}

export async function subscribeToPush({ fetcher = fetch, cookies, env = typeof window !== 'undefined' ? window : {}, nav = typeof navigator !== 'undefined' ? navigator : null } = {}) {
  if (!isPushSupported(env, nav)) {
    return { status: 'unsupported', subscription: null }
  }

  let permission = env.Notification.permission
  if (permission === 'default') {
    permission = await env.Notification.requestPermission()
  }
  if (permission !== 'granted') {
    return { status: permission, subscription: null }
  }

  const api = createApiService({ fetcher, cookies })
  const keyInfo = await api.pushPublicKey()
  if (!keyInfo?.configured || !keyInfo?.public_key) {
    return { status: 'unconfigured', subscription: null }
  }

  const registration = await pushRegistration(nav)
  if (!registration?.pushManager) return { status: 'unsupported', subscription: null }
  let subscription = await registration.pushManager.getSubscription()
  if (subscription && !sameApplicationServerKey(subscription, keyInfo.public_key)) {
    await subscription.unsubscribe().catch(() => {})
    subscription = null
  }
  const newSubscription = !subscription
  if (newSubscription) {
    subscription = await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(keyInfo.public_key),
    })
  }

  const json = subscription.toJSON()
  try {
    await api.subscribePush({ endpoint: json.endpoint, keys: json.keys })
  } catch (failure) {
    if (newSubscription) await subscription.unsubscribe().catch(() => {})
    throw failure
  }
  return { status: 'subscribed', subscription }
}

export async function unsubscribeFromPush({ fetcher = fetch, cookies, nav = typeof navigator !== 'undefined' ? navigator : null } = {}) {
  const subscription = await getCurrentSubscription(nav)
  if (!subscription) {
    return { status: 'none' }
  }
  const json = subscription.toJSON()
  try { await createApiService({ fetcher, cookies }).unsubscribePush(json.endpoint) }
  finally { await subscription.unsubscribe() }
  return { status: 'unsubscribed' }
}

export async function syncPushSubscription({ fetcher = fetch, cookies, env = typeof window !== 'undefined' ? window : {}, nav = typeof navigator !== 'undefined' ? navigator : null } = {}) {
  if (!isPushSupported(env, nav) || env.Notification.permission !== 'granted') {
    return { status: 'skipped' }
  }
  const registration = await pushRegistration(nav)
  let subscription = await registration?.pushManager?.getSubscription()
  if (!subscription) {
    return { status: 'none' }
  }
  const api = createApiService({ fetcher, cookies })
  const keyInfo = await api.pushPublicKey().catch(() => null)
  if (keyInfo?.configured && keyInfo?.public_key && !sameApplicationServerKey(subscription, keyInfo.public_key)) {
    await subscription.unsubscribe().catch(() => {})
    subscription = await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(keyInfo.public_key),
    })
  }
  const json = subscription.toJSON()
  await api.subscribePush({ endpoint: json.endpoint, keys: json.keys })
  return { status: 'synced' }
}
