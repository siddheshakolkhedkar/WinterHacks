export async function photoData(file) {
  if (!file?.type.startsWith('image/')) throw new Error('Choose an image file.')
  const bitmap = await createImageBitmap(file)
  try {
    return imageFrom(bitmap, bitmap.width, bitmap.height)
  } finally {
    bitmap.close()
  }
}

export function imageFrom(source, width, height) {
  if (!width || !height) throw new Error('The image is not ready yet.')
  const ratio = Math.min(1, 1200 / Math.max(width, height))
  const canvas = document.createElement('canvas')
  canvas.width = Math.max(1, Math.round(width * ratio))
  canvas.height = Math.max(1, Math.round(height * ratio))
  canvas.getContext('2d').drawImage(source, 0, 0, canvas.width, canvas.height)
  return canvas.toDataURL('image/jpeg', 0.82)
}

export async function notificationPermission() {
  if (!('Notification' in window)) throw new Error('Browser notifications are unavailable here.')
  if (await Notification.requestPermission() !== 'granted') throw new Error('Notifications are blocked. You can change this in your browser settings.')
}

export function speak(message, locale) {
  if (!window.speechSynthesis || !window.SpeechSynthesisUtterance) return Promise.reject(new Error('Audio is unavailable. Read the information on screen.'))
  return new Promise((resolve, reject) => {
    const utterance = new SpeechSynthesisUtterance(message)
    utterance.lang = locale === 'en' ? 'en-IN' : locale + '-IN'
    utterance.onend = resolve
    utterance.onerror = () => reject(new Error('Audio could not play. Read the information on screen.'))
    window.speechSynthesis.speak(utterance)
  })
}
