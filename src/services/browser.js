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
  return imageCanvas(source, width, height, 1200).toDataURL('image/jpeg', 0.82)
}

function imageCanvas(source, width, height, maxSide) {
  if (!width || !height) throw new Error('The image is not ready yet.')
  const ratio = Math.min(1, maxSide / Math.max(width, height))
  const canvas = document.createElement('canvas')
  canvas.width = Math.max(1, Math.round(width * ratio))
  canvas.height = Math.max(1, Math.round(height * ratio))
  canvas.getContext('2d').drawImage(source, 0, 0, canvas.width, canvas.height)
  return canvas
}

export function captureLabel(video) {
  const canvas = imageCanvas(video, video.videoWidth, video.videoHeight, 1920)
  return new Promise((resolve, reject) => {
    canvas.toBlob(blob => {
      if (blob) resolve(new File([blob], 'medicine-label.jpg', { type: 'image/jpeg' }))
      else reject(new Error('The photo could not be captured. Try again or choose a photo.'))
    }, 'image/jpeg', 0.9)
  })
}

export async function notificationPermission() {
  if (!('Notification' in window)) throw new Error('Browser notifications are unavailable here.')
  if (await Notification.requestPermission() !== 'granted') throw new Error('Notifications are blocked. You can change this in your browser settings.')
}

export function stopSpeaking() {
  window.speechSynthesis?.cancel()
}

export function speak(message, locale) {
  if (!window.speechSynthesis || !window.SpeechSynthesisUtterance) return Promise.reject(new Error('Audio is unavailable. Read the information on screen.'))
  window.speechSynthesis.cancel()
  return new Promise((resolve, reject) => {
    const utterance = new window.SpeechSynthesisUtterance(message)
    utterance.lang = locale === 'en' ? 'en-IN' : locale + '-IN'
    utterance.onend = resolve
    utterance.onerror = () => reject(new Error('Audio could not play. Read the information on screen.'))
    window.speechSynthesis.speak(utterance)
  })
}
