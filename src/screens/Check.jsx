import React, { useEffect, useState } from 'react'
import { ChevronDown, Volume2 } from 'lucide-react'
import { useSearchParams } from 'react-router-dom'
import { DoseActions } from '../components/DoseActions.jsx'
import ScannerCamera from '../components/ScannerCamera.jsx'
import { Button, DoseRow, GlassCard, Notice, Sheet, StatusChip, useAction } from '../components/ui.jsx'
import { dateKey } from '../domain/medication.js'
import { checkDose, expectedLabel, extractedLabel, isUuid, scanOutcomes, verificationTarget } from '../domain/scanner.js'
import { service } from '../services/api.js'
import { speak } from '../services/browser.js'
import { useApp } from '../state/AppState.jsx'

const demoOutcomes = { correct: 'match', wrong: 'mismatch', uncertain: 'uncertain' }

function Verification({ dose, medicine, target }) {
  const { data, demo, locale, preferences, run, t } = useApp()
  const [result, setResult] = useState(null)
  const [attempt, setAttempt] = useState(0)
  const [sample, setSample] = useState('correct')
  const [assisted, setAssisted] = useState(false)
  const { act, pending, error, setError } = useAction()
  const [chip, title, description] = result ? scanOutcomes[result.status] : []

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

  return <>
    {(!result || !result.sample) && <ScannerCamera key={attempt} onScan={scan} busy={pending} complete={Boolean(result)} />}
    <Notice>{t(error)}</Notice>
    {result && <GlassCard className="stack" aria-live="polite">
      <h2><StatusChip status={chip} title={title} /></h2>
      <p>{t(description)}</p>
      {result.reasons.length > 0 && <ul>{result.reasons.map((reason, index) => <li key={index}>{t(reason)}</li>)}</ul>}
      {result.sample && <small>{t('Simulated label check')}</small>}
      {demo && !result.sample && <small>{t('Demo mode leaves actual photos unverified.')}</small>}
      <details><summary>{t('Detected label')}</summary><p>{result.detected || extractedLabel(result.extracted_identity) || t('No readable label details.')}</p></details>
      <details><summary>{t('Expected medicine')}</summary><p>{expectedLabel(medicine) || t('No readable label details.')}</p></details>
      <div className="actions">
        <Button variant="soft" disabled={pending} onClick={() => act(async () => {
          if (!preferences.speech) throw new Error('Enable spoken reminders in Settings to hear the result.')
          await speak(t(title) + '. ' + t(description), locale)
        })}><Volume2 size={18} aria-hidden />{t('Replay result')}</Button>
        <Button variant="soft" disabled={pending} onClick={reset}>{t('Scan again')}</Button>
        {demo && result.status === 'uncertain' && data.patient?.linked && <Button disabled={pending || assisted} onClick={() => act(async () => {
          await run('mutate', 'alert', { key: dose.id + ':help', type: 'scan-help', medicine: medicine.name, time: dose.time })
          setAssisted(true)
        })}>{t('Ask caregiver')}</Button>}
      </div>
      {assisted && <Notice>{t('Help request added to demo alerts.')}</Notice>}
      {result.status === 'uncertain' && !data.patient?.linked && <Notice>{t('No caregiver linked')}</Notice>}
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
  const { data, demo, doses, dosesFor, now, run, t } = useApp()
  const [params, setParams] = useSearchParams()
  const [select, setSelect] = useState(false)
  const [retry, setRetry] = useState(0)
  const [todayRecords, setTodayRecords] = useState(null)
  const [requestedRecord, setRequestedRecord] = useState(null)
  const [loadError, setLoadError] = useState('')
  const [detailError, setDetailError] = useState(null)
  const [refreshError, setRefreshError] = useState('')
  const requestedDose = params.get('dose')
  const requestedMedicine = params.get('medicine')
  const medicines = data.medicines.filter(item => !item.archived && isUuid(item.id))
  const loadedToday = todayRecords !== null
  const todayFailed = Boolean(loadError)

  useEffect(() => {
    if (demo || !data.patient?.id) return
    let active = true
    setLoadError('')
    service.todayDoses().then(response => {
      if (active) setTodayRecords(response.doses)
    }).catch(error => { if (active) setLoadError(error.message) })
    return () => { active = false }
  }, [demo, data.patient?.id, retry])

  const foundToday = todayRecords?.some(record => record.id === requestedDose && record.status !== 'cancelled')
  useEffect(() => {
    if (demo || !isUuid(requestedDose) || foundToday || (!loadedToday && !todayFailed)) return
    let active = true
    setDetailError(null)
    service.getDose(requestedDose).then(response => { if (active) setRequestedRecord(response) })
      .catch(error => { if (active) setDetailError({ id: requestedDose, message: error.message }) })
    return () => { active = false }
  }, [demo, requestedDose, foundToday, loadedToday, todayFailed, retry])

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
    options = (todayRecords ?? []).map(record => checkDose(record, data.medicines, now)).filter(Boolean)
    if (requestedRecord?.id === requestedDose && !options.some(option => option.id === requestedDose)) {
      const historical = checkDose(requestedRecord, data.medicines, now)
      if (historical) options.push(historical)
    }
  }
  const dose = requestedDose ? options.find(item => item.id === requestedDose) : requestedMedicine ? null :
    options.filter(item => ['due', 'unconfirmed'].includes(item.status)).at(-1) ?? options.find(item => item.status === 'upcoming')
  const medicine = dose?.medicine ?? (!requestedDose && requestedMedicine ? medicines.find(item => item.id === requestedMedicine) : null)
  const target = verificationTarget(dose, medicine)
  const canVerify = medicine && (demo || target)
  const detailFailure = detailError?.id === requestedDose ? detailError.message : ''
  const loading = !demo && data.patient && (!loadedToday && !todayFailed ||
    isUuid(requestedDose) && !dose && !detailFailure && requestedRecord?.id !== requestedDose)
  const missingSelection = (requestedDose || requestedMedicine) && !medicine && !loading && !detailFailure

  async function recordDose(status) {
    const { dose: updated } = await service.recordDose(dose.doseRecordId, status)
    setTodayRecords(current => current?.map(record => record.id === updated.id ? updated : record) ?? current)
    setRequestedRecord(current => current?.id === updated.id ? updated : current)
    try { await run('refresh'); setRefreshError('') }
    catch { setRefreshError('The workspace could not refresh. Retry the refresh to check the saved data.') }
  }

  return <div className="stack check-screen">
    <Button variant="soft" className="dose-selector" disabled={!options.length && (demo || !medicines.length)} onClick={() => setSelect(true)}>
      {medicine ? [medicine.name, dose?.time].filter(Boolean).join(' · ') : t(demo ? 'Choose a scheduled dose' : 'Choose a medicine or scheduled dose')} <ChevronDown size={16} aria-hidden />
    </Button>
    {loading && <p role="status">{t('Please wait…')}</p>}
    {(loadError || detailFailure) && <GlassCard className="stack"><Notice>{t(detailFailure || loadError)}</Notice>
      <Button variant="soft" onClick={() => setRetry(value => value + 1)}>{t('Retry')}</Button></GlassCard>}
    {missingSelection && <Notice>{t('The selected medicine or dose is unavailable. Choose another one.')}</Notice>}
    {!canVerify && !loading && !missingSelection && !detailFailure && <GlassCard><p>{t(demo || !medicines.length ? 'No doses scheduled' : 'Choose a medicine or scheduled dose before scanning.')}</p></GlassCard>}
    {canVerify && <Verification key={dose ? 'dose-' + dose.id : 'medicine-' + medicine.id} dose={dose} medicine={medicine} target={target} />}
    {!demo && dose?.doseRecordId && ['due', 'unconfirmed'].includes(dose.status) && <GlassCard className="stack">
      <h2>{t('Record this dose separately')}</h2><DoseActions dose={dose} onRecord={recordDose} />
    </GlassCard>}
    <Notice>{t(refreshError)}</Notice>
    {select && <Sheet title={t(demo ? 'Dose selection' : 'Choose a medicine or scheduled dose')} onClose={() => setSelect(false)}>
      {options.map(option => <div key={option.id}><small>{option.day}</small>
        <DoseRow dose={option} onClick={() => { setParams({ dose: option.id }); setSelect(false) }} /></div>)}
      {!demo && medicines.length > 0 && <section className="stack"><h3>{t('Medicines')}</h3>{medicines.map(option =>
        <Button key={option.id} variant="soft" onClick={() => { setParams({ medicine: option.id }); setSelect(false) }}>{option.name}</Button>)}</section>}
    </Sheet>}
  </div>
}

export default function CheckScreen() {
  const { data } = useApp()
  return <CheckSelection key={data.patient?.id ?? data.session?.id} />
}
