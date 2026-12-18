(function () {
  const DEFAULT_TITLE = 'Medicine reminder'
  const DEFAULT_BODY = 'Please open the app to check your scheduled medicine.'
  const DEFAULT_ICON = '/icons/icon-192.png'
  const DEFAULT_TARGET = '/#/patient'

  function parsePushPayload(rawText) {
    if (!rawText) return { title: DEFAULT_TITLE, body: DEFAULT_BODY, tag: 'medicine-assistant', data: { url: DEFAULT_TARGET } }
    try {
      const parsed = JSON.parse(rawText)
      const title = typeof parsed?.title === 'string' && parsed.title.trim() ? parsed.title : DEFAULT_TITLE
      const body = typeof parsed?.body === 'string' && parsed.body.trim() ? parsed.body : DEFAULT_BODY
      const tag = typeof parsed?.tag === 'string' && parsed.tag.trim() ? parsed.tag : 'medicine-assistant'
      const rawUrl = typeof parsed?.data?.url === 'string' ? parsed.data.url : DEFAULT_TARGET
      const url = rawUrl.startsWith('/#/') ? rawUrl : DEFAULT_TARGET
      return { title, body, tag, data: { url, notification_id: parsed?.data?.notification_id ?? null, type: parsed?.data?.type ?? null } }
    } catch {
      return { title: DEFAULT_TITLE, body: DEFAULT_BODY, tag: 'medicine-assistant', data: { url: DEFAULT_TARGET } }
    }
  }

  function resolveSafeTargetUrl(rawUrl, origin) {
    const path = typeof rawUrl === 'string' && rawUrl.startsWith('/#/') ? rawUrl : DEFAULT_TARGET
    return new URL(path, origin).toString()
  }

  if (typeof globalThis !== 'undefined') {
    globalThis.__swPushHelpers = { parsePushPayload, resolveSafeTargetUrl }
  }

  if (typeof self !== 'undefined' && typeof self.addEventListener === 'function') {
    self.addEventListener('push', event => {
      const payload = parsePushPayload(event?.data ? event.data.text() : '')
      event.waitUntil(
        self.registration.showNotification(payload.title, {
          body: payload.body,
          icon: DEFAULT_ICON,
          badge: DEFAULT_ICON,
          tag: payload.tag,
          data: payload.data,
        }),
      )
    })

    self.addEventListener('notificationclick', event => {
      event.notification.close()
      const targetUrl = resolveSafeTargetUrl(event.notification?.data?.url, self.location.origin)
      event.waitUntil((async () => {
        const clients = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
        for (const client of clients) {
          if (client.url.startsWith(self.location.origin) && 'focus' in client) {
            if ('navigate' in client && client.url !== targetUrl) {
              await client.navigate(targetUrl).catch(() => {})
            }
            return client.focus()
          }
        }
        return self.clients.openWindow(targetUrl)
      })())
    })
  }
})()
