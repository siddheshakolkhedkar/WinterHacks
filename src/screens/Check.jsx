import React, { useEffect, useRef, useState } from 'react'
import { Camera, ChevronDown, ImagePlus, ScanLine, Volume2 } from 'lucide-react'
import { useSearchParams } from 'react-router-dom'
import { Button, DoseRow, GlassCard, Notice, Sheet, StatusChip, useAction } from '../components/ui.jsx'
import { dateKey, label } from '../domain/medication.js'
import { service } from '../services/api.js'
import { imageFrom, photoData, speak } from '../services/browser.js'
import { useApp } from '../state/AppState.jsx'

const resultText = {
  correct: 'The required label details match the scheduled medicine. A label match cannot establish that a medicine is safe for you.',
  wrong: 'The label contains details that conflict with the scheduled medicine.',
  uncertain: 'The label could not be verified. Try a clear photo of the complete label or ask your caregiver for help.',
}

export default function CheckScreen() {
  const { doses, dosesFor, data, demo, locale, now, preferences, run, t } = useApp()
  const [params, setParams] = useSearchParams()
  const [select, setSelect] = useState(false)
  const [photo, setPhoto] = useState('')
  const [result, setResult] = useState(null)
  const [sample, setSample] = useState('correct')
  const [stream, setStream] = useState(null)
  const [assisted, setAssisted] = useState(false)
  const video = useRef(null)
  const live = useRef(null)
  const mounted = useRef(false)
  const file = useRef(null)
  const { act, pending, error, setError } = useAction()
  const tomorrow = new Date(now)
  tomorrow.setDate(now.getDate() + 1)
  const options = [...doses, ...dosesFor(dateKey(tomorrow))]
  const param = result?.doseId ?? params.get('dose')
  const selectedDay = param?.split('/')[1]
  if (selectedDay && !options.some(item => item.id === param) && /^\d{4}-\d{2}-\d{2}$/.test(selectedDay)) {
    const historical = dosesFor(selectedDay).find(item => item.id === param)
    if (historical) options.push(historical)
  }
  const dose = options.find(item => item.id === param) ?? doses.filter(item => ['due', 'unconfirmed'].includes(item.status)).at(-1) ?? options.find(item => item.status === 'upcoming')
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false; live.current?.getTracks().forEach(track => track.stop()) }
  }, [])
  useEffect(() => { if (video.current && stream) video.current.srcObject = stream }, [stream, photo, result])
  function reset() {
    setPhoto(''); setResult(null); setAssisted(false); setError('')
  }
  async function start() {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error('Camera access needs a supported browser and a secure connection. You can choose a photo instead.')
    try {
      const media = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: { ideal: 'environment' } } })
      if (!mounted.current) { media.getTracks().forEach(track => track.stop()); return }
      live.current = media
      setStream(media)
    } catch {
      throw new Error('Camera access is unavailable. Check permissions or choose a photo.')
    }
  }
  async function scan(image, sampleResult) {
    setPhoto(image || '')
    setResult(null)
    setAssisted(false)
    live.current?.getTracks().forEach(track => track.stop())
    live.current = null
    setStream(null)
    try {
      const response = await service.scan({ doseId: dose.id, medicine: dose.medicine, image, sample: sampleResult })
      setResult({ ...(Object.hasOwn(resultText, response.status) ? response : { status: 'uncertain' }), doseId: dose.id })
    } catch {
      setResult({ status: 'uncertain', failed: true, doseId: dose.id })
    }
  }
  return <div className="stack check-screen">
    <Button variant="soft" className="dose-selector" disabled={pending || !options.length} onClick={() => setSelect(true)}>
      {dose ? dose.medicine.name + ' · ' + dose.time : t('Choose a scheduled dose')} <ChevronDown size={16} />
    </Button>
    {!dose && <GlassCard><p>{t('No doses scheduled')}</p></GlassCard>}
    {dose && <><div className="glass camera-preview">
      {photo ? <img src={photo} alt="Captured medicine packaging" /> : result ? <div className="viewfinder-label"><ScanLine size={33} />{result.sample ? 'Simulated label check' : t('Not sure')}</div> : <>
        {stream && <video ref={video} autoPlay playsInline muted aria-label="Live camera preview" />}
        <div className="viewfinder" aria-hidden="true"><i /><i /><i /><i /></div>
        {!stream && <div className="viewfinder-label"><ScanLine size={34} />{t('Hold the medicine label inside the frame')}</div>}
      </>}
    </div>
    {!result && <div className="capture-controls">
      <Button variant="camera" className="capture-button" disabled={pending} aria-label={t(stream ? 'Capture label' : 'Start camera')} onClick={() => act(() => stream ? scan(imageFrom(video.current, video.current.videoWidth, video.current.videoHeight)) : start())}><Camera size={29} /></Button>
      <small>{pending ? 'Please wait…' : t(stream ? 'Capture label' : 'Start camera')}</small>
      <input ref={file} type="file" accept="image/*" hidden onChange={event => {
        const selected = event.target.files[0]
        event.target.value = ''
        if (selected) act(async () => scan(await photoData(selected)))
      }} />
      <Button variant="soft" disabled={pending} onClick={() => file.current.click()}><ImagePlus size={17} />{t('Choose photo')}</Button>
    </div>}
    {result && <GlassCard className="stack">
      <h2><StatusChip status={result.status} /></h2>
      <p>{t(resultText[result.status])}</p>
      {result.sample && <small>Simulated result · Sample label evidence</small>}
      {demo && !result.sample && <small>Demo mode leaves actual photos unverified.</small>}
      {result.failed && <small>The scanner service was unavailable.</small>}
      <details><summary>{t('Detected label')}</summary><p>{result.detected || 'No readable label details.'}</p></details>
      <details><summary>{t('Expected medicine')}</summary><p>{dose.medicine.name} · {label(dose.medicine)} · {dose.medicine.form} · {dose.medicine.release}</p></details>
      <div className="actions">
        <Button variant="soft" disabled={pending} onClick={() => act(async () => {
          if (!preferences.speech) throw new Error('Enable spoken reminders in Settings to hear the result.')
          await speak(t(({ correct: 'Correct', wrong: 'Wrong', uncertain: 'Not sure' })[result.status]) + '. ' + dose.medicine.name, locale)
        })}><Volume2 size={18} />{t('Replay result')}</Button>
        <Button variant="soft" disabled={pending} onClick={reset}>{t('Retry')}</Button>
        {result.status === 'uncertain' && data.patient?.linked && <Button disabled={pending || assisted} onClick={() => act(async () => {
          await run('mutate', 'alert', { key: dose.id + ':help', type: 'scan-help', medicine: dose.medicine.name, time: dose.time })
          setAssisted(true)
        })}>{t('Ask caregiver')}</Button>}
      </div>
      {assisted && <Notice>{demo ? 'Help request added to demo alerts.' : 'Help request sent.'}</Notice>}
      {result.status === 'uncertain' && !data.patient?.linked && <Notice>{t('No caregiver linked')}</Notice>}
    </GlassCard>}
    <Notice>{error}</Notice>
    {demo && !result && <GlassCard className="stack demo-panel"><h2>Demo scan</h2>
      <label>Simulated result<select value={sample} onChange={event => setSample(event.target.value)}><option value="correct">Matching label</option><option value="wrong">Different medicine</option><option value="uncertain">Incomplete label</option></select></label>
      <Button variant="soft" disabled={pending} onClick={() => act(() => scan('', sample))}>Run sample scan</Button>
    </GlassCard>}</>}
    {select && <Sheet title={t('Dose selection')} onClose={() => setSelect(false)}>{options.map(option =>
      <div key={option.id}><small>{option.day}</small><DoseRow dose={option} onClick={() => { setParams({ dose: option.id }); setSelect(false); reset() }} /></div>)}</Sheet>}
  </div>
}
