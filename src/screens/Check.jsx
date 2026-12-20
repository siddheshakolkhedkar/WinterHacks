import React, { useEffect, useState } from 'react'
import { AlertTriangle, CheckCircle2, HelpCircle, Volume2 } from 'lucide-react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { DoseActions } from '../components/DoseActions.jsx'
import ScannerCamera from '../components/ScannerCamera.jsx'
import { Button, DoseRow, GlassCard, Notice, PhotoTile, Sheet, useAction } from '../components/ui.jsx'
import { dateKey, label, mapBackendDose } from '../domain/medication.js'
import { formatDisplayTime } from '../domain/medicineCatalog.js'
import { expectedLabel, extractedLabel, isUuid, verificationTarget } from '../domain/scanner.js'
import { service } from '../services/api.js'
import { speak } from '../services/browser.js'
import { useApp } from '../state/AppState.jsx'

const demoOutcomes = { correct: 'match', wrong: 'mismatch', uncertain: 'uncertain' }
const resultMeta = {
  match: {
    cls: 'result-match',
    Icon: CheckCircle2,
    color: '#2F7D57',
    heading: 'Medicine label matches',
    desc: 'The visible label matches your scheduled medicine.',
  },
  mismatch: {
    cls: 'result-mismatch',
    Icon: AlertTriangle,
    color: '#B4413A',
    heading: 'Different medicine detected',
    desc: 'This label does not match your scheduled medicine.',
  },
  uncertain: {
    cls: 'result-uncertain',
    Icon: HelpCircle,
    color: '#8A5A00',
    heading: "We couldn't confirm this medicine",
    desc: 'Try another photo with the name and strength clearly visible.',
  },
}

function Verification({ dose, medicine, target, autoStart, onBack }) {
  const { data, demo, locale, preferences, run, t } = useApp()
  const [result, setResult] = useState(null)
  const [attempt, setAttempt] = useState(0)
  const [sample, setSample] = useState('correct')
  const [assisted, setAssisted] = useState(false)
  const { act, pending, error, setError } = useAction()
  const meta = result ? resultMeta[result.status] ?? resultMeta.uncertain : null

  function scan(file, simulation) {
    return act(async () => {
      const response = await service.scan(demo ? { medicine, sample: simulation } : { file, target })
      setResult(demo ? { ...response, status: demoOutcomes[response.status], reasons: [] } : response)
    })
  }

  function reset() {
    setResult(null)
    setAssisted(false)
    setError('')
    setAttempt(value => value + 1)
  }

  const eligibleForTaken = dose && ['due', 'unconfirmed'].includes(dose.status)

  return <>
    {(!result || !result.sample) && <ScannerCamera key={attempt} onScan={scan} busy={pending} complete={Boolean(result)} autoStart={autoStart} onBack={onBack} />}
    <Notice>{t(error)}</Notice>
    {result && meta && <GlassCard className={`stack ${meta.cls}`} aria-live="polite">
      <div className="media-row">
        <meta.Icon size={26} color={meta.color} aria-hidden />
        <div>
          <h2>{t(meta.heading)}</h2>
          <p>{t(meta.desc)}</p>
        </div>
      </div>
      {result.reasons?.length > 0 && <ul>{result.reasons.map((reason, index) => <li key={index}>{t(reason)}</li>)}</ul>}
      {result.sample && <small>{t('Simulated label check')}</small>}
      <details><summary>{t('Detected label')}</summary><p>{result.detected || extractedLabel(result.extracted_identity) || t('No readable label details.')}</p></details>
      <details><summary>{t('Expected medicine')}</summary><p>{expectedLabel(medicine) || t('No readable label details.')}</p></details>

      {result.status === 'match' && eligibleForTaken && <div className="stack">
        <DoseActions dose={dose} />
      </div>}

      <div className="actions">
        <Button variant="soft" disabled={pending} onClick={() => act(async () => {
          if (!preferences.speech) throw new Error('Enable spoken reminders in Settings to hear the result.')
          await speak(t(meta.heading) + '. ' + t(meta.desc), locale)
        })}><Volume2 size={18} aria-hidden />{t('Replay result')}</Button>
        {result.status === 'mismatch' && <Button variant="soft" disabled={pending} onClick={reset}>{t('Scan another packet')}</Button>}
        {result.status === 'uncertain' && <Button variant="soft" disabled={pending} onClick={reset}>{t('Retake photo')}</Button>}
        <Button variant="soft" onClick={onBack}>{t('Return to medicine')}</Button>
        {demo && result.status === 'uncertain' && data.patient?.linked && <Button disabled={pending || assisted} onClick={() => act(async () => {
          await run('mutate', 'alert', { key: dose.id + ':help', type: 'scan-help', medicine: medicine.name, time: dose.time })
          setAssisted(true)
        })}>{t('Ask caregiver')}</Button>}
      </div>
      {assisted && <Notice>{t('Help request added to demo alerts.')}</Notice>}
    </GlassCard>}

    {demo && !result && <GlassCard className="stack demo-panel"><h2>{t('Demo scan')}</h2>
      <label>{t('Simulated result')}<select value={sample} onChange={event => setSample(event.target.value)}>
        <option value="correct">{t('Matching label')}</option><option value="wrong">{t('Different medicine')}</option>
        <option value="uncertain">{t('Incomplete label')}</option>
      </select></label>
      <Button variant="soft" disabled={pending} onClick={() => scan(null, sample)}>{t('Run sample scan')}</Button>
    </GlassCard>}
  </>
}

function CheckSelection() {
  const { data, demo, doses, dosesFor, dosesError, dosesLoading, now, run, t } = useApp()
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const [select, setSelect] = useState(false)
  const [retry, setRetry] = useState(0)
  const [requestedRecord, setRequestedRecord] = useState(null)
  const [loadError, setLoadError] = useState('')
  const [detailError, setDetailError] = useState(null)
  const requestedDose = params.get('dose')
  const requestedMedicine = params.get('medicine')
  const autoStart = params.get('autostart') === '1'
  const medicines = data.medicines.filter(item => !item.archived && isUuid(item.id))
  const foundToday = doses.some(record => record.id === requestedDose && record.status !== 'cancelled')

  useEffect(() => {
    if (demo || !data.patient?.id || !isUuid(requestedDose) || foundToday || dosesLoading) return
    let active = true
    setDetailError(null)
    service.doseDetail(requestedDose).then(response => { if (active) setRequestedRecord(response) })
      .catch(error => { if (active) setDetailError({ id: requestedDose, message: error.message }) })
    return () => { active = false }
  }, [demo, data.patient?.id, requestedDose, foundToday, dosesLoading, retry])

  let options
  if (demo) {
    const tomorrow = new Date(now)
    tomorrow.setDate(now.getDate() + 1)
    options = [...doses, ...dosesFor(dateKey(tomorrow))]
    const day = requestedDose?.split('/')[1]
    if (/^\d{4}-\d{2}-\d{2}$/.test(day) && !options.some(item => item.id === requestedDose)) {
      const historical = dosesFor(day).find(item => item.id === requestedDose)
      if (historical) options.push(historical)
    }
  } else {
    options = doses.filter(record => record.status !== 'cancelled')
    if (requestedRecord?.id === requestedDose && requestedRecord.status !== 'cancelled' && !foundToday) {
      options.push(mapBackendDose(requestedRecord, now, data.medicines))
    }
  }

  const dose = requestedDose
    ? options.find(item => item.id === requestedDose)
    : requestedMedicine
      ? null
      : options.length === 1
        ? options[0]
        : options.filter(item => ['due', 'unconfirmed'].includes(item.status) && !(item.snoozedUntil > now.getTime())).at(-1)
          ?? options.find(item => item.status === 'upcoming')
  const medicine = dose?.medicine ?? (!requestedDose && requestedMedicine ? medicines.find(item => item.id === requestedMedicine) : (!requestedDose && !options.length && medicines.length === 1 ? medicines[0] : null))
  const target = verificationTarget(dose, medicine)
  const canVerify = medicine && (demo || target)
  const detailFailure = detailError?.id === requestedDose ? detailError.message : ''
  const loading = !demo && data.patient && (dosesLoading || isUuid(requestedDose) && !dose && !detailFailure && requestedRecord?.id !== requestedDose)
  const missingSelection = (requestedDose || requestedMedicine) && !medicine && !loading && !detailFailure
  const hasMultipleChoices = options.length + (demo ? 0 : medicines.length) > 1

  async function retryLoad() {
    setLoadError('')
    try { await run('refresh') }
    catch (failure) { setLoadError(failure.message) }
    setRetry(value => value + 1)
  }

  return <div className="stack check-screen">
    <h1>{t('Check your medicine')}</h1>

    {medicine && <GlassCard className="stack">
      <small>{t('Checking against')}</small>
      <div className="media-row responsive-summary">
        <PhotoTile medicine={medicine} />
        <div>
          <strong>{medicine.name}</strong>
          <small>{[label(medicine), dose?.time ? formatDisplayTime(dose.time) : ''].filter(Boolean).join(' · ')}</small>
        </div>
        {hasMultipleChoices && <Button variant="soft" onClick={() => setSelect(true)}>{t('Change medicine')}</Button>}
      </div>
    </GlassCard>}

    {!medicine && !loading && (options.length > 0 || medicines.length > 0) && <GlassCard className="stack">
      <p>{t('Choose a scheduled medicine to check')}</p>
      {options.map(option => <DoseRow key={option.id} dose={{ ...option, time: formatDisplayTime(option.time) }}
        onClick={() => setParams({ dose: option.id })} />)}
      {!demo && medicines.map(option => <Button key={option.id} variant="soft" onClick={() => setParams({ medicine: option.id })}>{option.name}</Button>)}
    </GlassCard>}

    {loading && <p role="status">{t('Please wait…')}</p>}
    {(loadError || dosesError || detailFailure) && <GlassCard className="stack"><Notice>{t(detailFailure || loadError || dosesError)}</Notice>
      <Button variant="soft" disabled={dosesLoading} onClick={retryLoad}>{t('Retry')}</Button></GlassCard>}
    {missingSelection && <Notice>{t('The selected medicine or dose is unavailable. Choose another one.')}</Notice>}
    {!canVerify && !loading && !missingSelection && !detailFailure && !options.length && !medicines.length && <GlassCard><p>{t('No doses scheduled')}</p></GlassCard>}
    {canVerify && <Verification key={dose ? 'dose-' + dose.id : 'medicine-' + medicine.id} dose={dose} medicine={medicine} target={target}
      autoStart={autoStart} onBack={() => navigate('/patient')} />}

    {select && <Sheet title={t('Choose a scheduled dose')} onClose={() => setSelect(false)}>
      {options.map(option => <div key={option.id}><small>{option.day}</small>
        <DoseRow dose={{ ...option, time: formatDisplayTime(option.time) }} onClick={() => { setParams({ dose: option.id }); setSelect(false) }} /></div>)}
      {!demo && medicines.length > 0 && <section className="stack"><h3>{t('Medicines')}</h3>{medicines.map(option =>
        <Button key={option.id} variant="soft" onClick={() => { setParams({ medicine: option.id }); setSelect(false) }}>{option.name}</Button>)}</section>}
    </Sheet>}
  </div>
}

export default function CheckScreen() {
  const { data } = useApp()
  return <CheckSelection key={data.patient?.id ?? data.session?.id} />
}
