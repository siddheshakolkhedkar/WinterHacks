import React, { useEffect, useRef, useState } from 'react'
import { Button, PhotoTile } from './ui.jsx'
import { signedPhotoExpiry } from '../domain/medicineCatalog.js'
import { service } from '../services/api.js'
import { useApp } from '../state/AppState.jsx'

export default function ReferencePhoto({ medicine, reference, showRetry = false }) {
  const { now, t } = useApp()
  const [replacement, setReplacement] = useState(null)
  const [failure, setFailure] = useState(null)
  const requested = useRef(null)
  const errorRetry = useRef(null)
  const source = reference?.url ?? ''
  const key = reference ? reference.id + '|' + source : ''
  const url = replacement?.key === key ? replacement.url : source
  const expiry = signedPhotoExpiry(url)

  async function refresh() {
    if (!reference?.id || requested.current?.url === url) return
    const request = { url }
    requested.current = request
    try {
      const images = await service.listMedicineImages(medicine.id)
      const fresh = images.find(image => image.id === reference.id)?.url
      if (!fresh) throw new Error('Reference photo is unavailable.')
      if (requested.current === request) {
        setReplacement({ key, url: fresh })
        setFailure(null)
      }
    } catch {
      if (requested.current === request) setFailure({ key, url })
    }
  }

  useEffect(() => {
    if (expiry && now.getTime() >= expiry && requested.current?.url !== url) refresh()
  }, [key, url, expiry, now])

  const unavailable = !url || (failure?.key === key && failure.url === url)
  return <>
    <PhotoTile medicine={{ ...medicine, photo: unavailable ? '' : url }}
      onLoad={() => { errorRetry.current = null }}
      onError={() => {
        setFailure({ key, url })
        if (errorRetry.current !== reference.id) {
          errorRetry.current = reference.id
          refresh()
        }
      }} />
    {showRetry && reference && unavailable && <Button variant="soft" onClick={() => {
      requested.current = null
      errorRetry.current = reference.id
      refresh()
    }}>{t('Retry photo')}</Button>}
  </>
}
