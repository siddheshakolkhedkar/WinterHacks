import React, { useEffect, useRef, useState } from 'react'
import { Camera, ImagePlus, RefreshCw, RotateCcw, X } from 'lucide-react'
import { Button, GlassCard, Notice, useAction } from './ui.jsx'
import { scanImageTypes, validateScanImage } from '../domain/scanner.js'
import { captureLabel } from '../services/browser.js'
import { useApp } from '../state/AppState.jsx'

export default function ScannerCamera({ onScan, onPhoto, busy, complete, autoStart = false, onBack }) {
  const { t } = useApp()
  const { act, pending, error, setError } = useAction()
  const [photo, setPhoto] = useState(null)
  const [preview, setPreview] = useState('')
  const [stream, setStream] = useState(null)
  const [ready, setReady] = useState(false)
  const [permissionDenied, setPermissionDenied] = useState(false)
  const [facingMode, setFacingMode] = useState('environment')
  const [hasMultipleCameras, setHasMultipleCameras] = useState(false)
  const live = useRef(null)
  const mounted = useRef(false)
  const video = useRef(null)
  const picker = useRef(null)
  const startedOnce = useRef(false)

  useEffect(() => {
    mounted.current = true
    navigator.mediaDevices?.enumerateDevices?.().then(devices => {
      if (mounted.current) setHasMultipleCameras(devices.filter(d => d.kind === 'videoinput').length > 1)
    }).catch(() => {})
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

  async function start(nextFacing = facingMode) {
    setPermissionDenied(false)
    setError('')
    if (!navigator.mediaDevices?.getUserMedia) {
      setPermissionDenied(true)
      return
    }
    stop()
    try {
      const media = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: { ideal: nextFacing } } })
      if (!mounted.current) { media.getTracks().forEach(track => track.stop()); return }
      live.current = media
      setStream(media)
      setPhoto(null)
    } catch {
      setPermissionDenied(true)
    }
  }

  useEffect(() => {
    if (autoStart && !startedOnce.current && !complete && !photo) {
      startedOnce.current = true
      start('environment')
    }
  }, [autoStart, complete])

  function selectPhoto(file) {
    validateScanImage(file)
    stop()
    setPermissionDenied(false)
    setPhoto(file)
    onPhoto?.(file)
  }

  const hiddenPicker = <input ref={picker} type="file" accept={scanImageTypes} hidden onChange={event => {
    const selected = event.target.files?.[0]
    event.target.value = ''
    if (selected) act(() => selectPhoto(selected))
  }} />

  if (complete) return null

  // Captured photo preview state
  if (photo && preview) {
    return <div className="stack">
      <div className="glass camera-preview" aria-busy={pending || busy}>
        <img src={preview} alt={t('Medicine packaging photo')} onError={() => {
          setPhoto(null)
          setError('This photo could not be opened. Choose another photo.')
        }} />
      </div>
      {busy ? <p role="status">{t('Checking the medicine label…')}</p> : <div className="actions">
        <Button variant="soft" disabled={pending} onClick={() => { setPhoto(null); setError('') }}>
          <RotateCcw size={17} aria-hidden />{t('Retake photo')}
        </Button>
        <Button disabled={pending} onClick={() => onScan(photo)}>{t('Check medicine')}</Button>
      </div>}
      {hiddenPicker}
      <Notice>{t(error)}</Notice>
    </div>
  }

  // Camera permission denied state
  if (permissionDenied) {
    return <GlassCard className="stack">
      {hiddenPicker}
      <h3>{t('Camera access is turned off.')}</h3>
      <p>{t('Allow camera access in your browser settings, or choose a photo from your device.')}</p>
      <div className="actions">
        <Button disabled={pending || busy} onClick={() => picker.current?.click()}><ImagePlus size={17} aria-hidden />{t('Choose a photo')}</Button>
        <Button variant="soft" disabled={pending || busy} onClick={() => act(() => start())}>{t('Retry camera')}</Button>
        {onBack && <Button variant="soft" onClick={onBack}>{t('Go back')}</Button>}
      </div>
    </GlassCard>
  }

  // Live camera active state
  if (stream) {
    return <div className="stack">
      {hiddenPicker}
      <p className="field-hint">{t('Show the medicine name and strength on the packet.')}</p>
      <div className="glass camera-preview" aria-busy={pending || busy}>
        <video ref={video} autoPlay playsInline muted aria-label={t('Live camera preview')}
          onCanPlay={() => setReady(true)} onError={() => { stop(); setPermissionDenied(true) }} />
        <div className="viewfinder" aria-hidden="true"><i /><i /><i /><i /></div>
      </div>
      <div className="capture-controls">
        <Button variant="camera" className="capture-button" disabled={busy || pending || !ready} aria-label={t('Capture label')}
          onClick={() => act(async () => {
            const captured = await captureLabel(video.current)
            if (mounted.current) selectPhoto(captured)
          })}><Camera size={30} aria-hidden /></Button>
        <div className="actions">
          {hasMultipleCameras && <Button variant="soft" disabled={pending || busy} onClick={() => {
            const next = facingMode === 'environment' ? 'user' : 'environment'
            setFacingMode(next)
            act(() => start(next))
          }}><RefreshCw size={16} aria-hidden />{t('Switch camera')}</Button>}
          <Button variant="soft" disabled={pending || busy} onClick={() => picker.current?.click()}><ImagePlus size={16} aria-hidden />{t('Choose a photo')}</Button>
          <Button variant="soft" disabled={pending || busy} onClick={stop}><X size={16} aria-hidden />{t('Cancel')}</Button>
        </div>
      </div>
      <Notice>{t(error)}</Notice>
    </div>
  }

  // Camera inactive state (compact instructional card)
  return <GlassCard className="stack">
    {hiddenPicker}
    <div className="media-row">
      <span className="photo-tile"><Camera size={24} aria-hidden /></span>
      <div>
        <h2>{t("Let's check your medicine")}</h2>
        <p>{t('Show the medicine name and strength on the packet.')}</p>
      </div>
    </div>
    <div className="actions">
      <Button disabled={pending || busy} onClick={() => act(() => start())}><Camera size={18} aria-hidden />{t('Open camera')}</Button>
      <Button variant="soft" disabled={pending || busy} onClick={() => picker.current?.click()}><ImagePlus size={18} aria-hidden />{t('Choose a photo')}</Button>
    </div>
    <Notice>{t(error)}</Notice>
  </GlassCard>
}
