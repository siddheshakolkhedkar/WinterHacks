function csrfToken(cookies = () => (typeof document !== 'undefined' ? document.cookie : '')) {
  const raw = cookies() || ''
  const entries = raw.split(';').map(part => {
    const [name, ...value] = part.trim().split('=')
    return [name, value.join('=')]
  })
  const map = Object.fromEntries(entries)
  return map['__Host-medicine_csrf'] || map.medicine_csrf || ''
}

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
  if (!nav || !('serviceWorker' in nav)) return null
  const registration = await nav.serviceWorker.ready
  return registration.pushManager.getSubscription()
}

async function apiRequest(path, { method = 'GET', body, fetcher = fetch, cookies } = {}) {
  const headers = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (method !== 'GET') {
    const token = csrfToken(cookies)
    if (token) headers['X-CSRF-Token'] = token
  }
  const response = await fetcher('/api/v1' + path, {
    method,
    headers,
    mode: 'same-origin',
    credentials: 'same-origin',
    cache: 'no-store',
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  })
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    throw new Error(typeof data?.detail === 'string' ? data.detail : 'Push request failed.')
  }
  return data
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

  const keyInfo = await apiRequest('/push/public-key', { fetcher, cookies })
  if (!keyInfo?.configured || !keyInfo?.public_key) {
    return { status: 'unconfigured', subscription: null }
  }

  const registration = await nav.serviceWorker.ready
  let subscription = await registration.pushManager.getSubscription()
  if (!subscription) {
    subscription = await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(keyInfo.public_key),
    })
  }

  const json = subscription.toJSON()
  await apiRequest('/push/subscribe', {
    method: 'POST',
    body: { endpoint: json.endpoint, keys: json.keys },
    fetcher,
    cookies,
  })
  return { status: 'subscribed', subscription }
}

export async function unsubscribeFromPush({ fetcher = fetch, cookies, nav = typeof navigator !== 'undefined' ? navigator : null } = {}) {
  const subscription = await getCurrentSubscription(nav)
  if (!subscription) {
    return { status: 'none' }
  }
  const json = subscription.toJSON()
  await apiRequest('/push/unsubscribe', {
    method: 'POST',
    body: { endpoint: json.endpoint },
    fetcher,
    cookies,
  }).catch(() => {})
  await subscription.unsubscribe().catch(() => {})
  return { status: 'unsubscribed' }
}

export async function syncPushSubscription({ fetcher = fetch, cookies, env = typeof window !== 'undefined' ? window : {}, nav = typeof navigator !== 'undefined' ? navigator : null } = {}) {
  if (!isPushSupported(env, nav) || env.Notification.permission !== 'granted') {
    return { status: 'skipped' }
  }
  const subscription = await getCurrentSubscription(nav)
  if (!subscription) {
    return { status: 'none' }
  }
  const json = subscription.toJSON()
  await apiRequest('/push/subscribe', {
    method: 'POST',
    body: { endpoint: json.endpoint, keys: json.keys },
    fetcher,
    cookies,
  })
  return { status: 'synced' }
}
