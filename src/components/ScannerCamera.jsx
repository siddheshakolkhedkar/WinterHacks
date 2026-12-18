import React, { useEffect, useRef, useState } from 'react'
import { Camera, ImagePlus, ScanLine } from 'lucide-react'
import { Button, Notice, useAction } from './ui.jsx'
import { scanImageTypes, validateScanImage } from '../domain/scanner.js'
import { captureLabel } from '../services/browser.js'
import { useApp } from '../state/AppState.jsx'

export default function ScannerCamera({ onScan, onPhoto, busy, complete }) {
  const { t } = useApp()
  const { act, pending, error, setError } = useAction()
  const [photo, setPhoto] = useState(null)
  const [preview, setPreview] = useState('')
  const [stream, setStream] = useState(null)
  const [ready, setReady] = useState(false)
  const [retried, setRetried] = useState(false)
  const live = useRef(null)
  const mounted = useRef(false)
  const video = useRef(null)
  const picker = useRef(null)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      live.current?.getTracks().forEach(track => track.stop())
      live.current = null
    }
  }, [])
  useEffect(() => {
    if (!photo) { setPreview(''); return }
    const url = URL.createObjectURL(photo)
    setPreview(url)
    return () => URL.revokeObjectURL(url)
  }, [photo])
  useEffect(() => {
    if (stream && video.current) video.current.srcObject = stream
  }, [stream])

  function stop() {
    live.current?.getTracks().forEach(track => track.stop())
    live.current = null
    setStream(null)
    setReady(false)
  }

  async function start() {
    setRetried(true)
    if (!navigator.mediaDevices?.getUserMedia) {
      throw new Error('Camera access needs a supported browser and a secure connection. You can choose a photo instead.')
    }
    try {
      const media = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: { ideal: 'environment' } } })
      if (!mounted.current) { media.getTracks().forEach(track => track.stop()); return }
      live.current = media
      setStream(media)
      setPhoto(null)
    } catch {
      throw new Error('Camera access is unavailable. Check permissions or choose a photo.')
    }
  }

  function selectPhoto(file) {
    validateScanImage(file)
    stop()
    setPhoto(file)
    onPhoto?.(file)
  }

  const cameraLabel = stream ? 'Capture label' : retried ? 'Retry camera' : 'Start camera'
  return <div className="stack">
    <div className="glass camera-preview" aria-busy={pending || busy}>
      {photo && preview ? <img src={preview} alt={t('Medicine packaging photo')} onError={() => {
        setPhoto(null)
        setError('This photo could not be opened. Choose another photo.')
      }} /> : <>
        {stream && <video ref={video} autoPlay playsInline muted aria-label={t('Live camera preview')}
          onCanPlay={() => setReady(true)} onError={() => { stop(); setError('Camera access is unavailable. Check permissions or choose a photo.') }} />}
        <div className="viewfinder" aria-hidden="true"><i /><i /><i /><i /></div>
        {!stream && <div className="viewfinder-label"><ScanLine size={34} aria-hidden />{t('Hold the medicine label inside the frame')}</div>}
      </>}
    </div>
    {!complete && <div className="capture-controls">
      <Button variant="camera" className="capture-button" disabled={busy || pending || (stream && !ready)} aria-label={t(cameraLabel)}
        onClick={() => act(async () => {
          if (!stream) return start()
          const captured = await captureLabel(video.current)
          if (mounted.current) selectPhoto(captured)
        })}><Camera size={29} aria-hidden /></Button>
      <small>{t(cameraLabel)}</small>
      <input ref={picker} type="file" accept={scanImageTypes} hidden onChange={event => {
        const selected = event.target.files[0]
        event.target.value = ''
        if (selected) act(() => selectPhoto(selected))
      }} />
      <div className="actions">
        <Button variant="soft" disabled={pending || busy} onClick={() => picker.current.click()}><ImagePlus size={17} aria-hidden />{t('Choose photo')}</Button>
        {photo && <Button disabled={pending || busy} onClick={() => onScan(photo)}>{t('Scan photo')}</Button>}
      </div>
      {(pending || busy) && <p role="status">{t('Please wait…')}</p>}
    </div>}
    <Notice>{t(error)}</Notice>
  </div>
}
