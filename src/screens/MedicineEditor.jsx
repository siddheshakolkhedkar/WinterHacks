import React, { useEffect, useId, useRef, useState } from 'react'
import { Camera, ChevronDown, Plus, Upload, X } from 'lucide-react'
import { Button, Confirm, GlassCard, Notice, PhotoTile, Sheet, useAction, useModal } from '../components/ui.jsx'
import ReferencePhoto from '../components/ReferencePhoto.jsx'
import ScannerCamera from '../components/ScannerCamera.jsx'
import {
  DOSE_UNITS, FORMULATIONS, RELEASE_TYPES, STOCK_UNITS, STRENGTH_UNITS,
  blankIngredient, estimateRemainingDays, formatDisplayTime, hasManualIdentity, identityDraft,
  identityPayload, optionListWithValue, pluralUnit, scheduleDraft, schedulePayload, stockDraft,
  stockPayload, validateMedicineStep1, validateMedicineStep2, validateMedicineStep3,
} from '../domain/medicineCatalog.js'
import { reviewExtraction, scanImageTypes, validateScanImage } from '../domain/scanner.js'
import { service } from '../services/api.js'
import { useApp } from '../state/AppState.jsx'

const identityFields = [
  ['brand_name', 'Medicine name', 250], ['generic_label', 'Generic name', 250],
  ['formulation', 'Formulation', 120], ['manufacturer', 'Manufacturer', 250],
]
const ingredientFields = [
  ['name', 'Ingredient', 250], ['strength', 'Strength', 60], ['unit', 'Unit', 60],
  ['salt', 'Salt', 250], ['release_type', 'Release', 120],
]
const ambiguous = error => !error.status || error.status >= 500

function PrintedEvidence({ identity }) {
  const { t } = useApp()
  const productFields = [...identityFields, ['composition_text', 'Composition']]
  const rows = (evidence, fields) => fields.filter(([key]) => evidence?.[key]).map(([key, title]) =>
    <div key={key}><strong>{t(title)}</strong><p>{evidence[key]}</p></div>)
  const product = rows(identity.evidence, productFields)
  const ingredients = (identity.ingredients ?? []).map(item => rows(item.evidence, ingredientFields)).filter(values => values.length)
  if (!product.length && !ingredients.length) return null
  return <details><summary>{t('Printed label evidence')}</summary>{product}
    {ingredients.map((values, index) => <div key={index}>{values}</div>)}
  </details>
}

function FieldLabel({ label, required = false, optional = false }) {
  const { t } = useApp()
  return <span className="field-label">
    {t(label)}
    {required && <span className="required-mark" aria-hidden="true">*</span>}
    {optional && <span className="optional-mark">({t('optional')})</span>}
  </span>
}

function focusInvalidField(container, fieldNames) {
  if (!container) return
  for (const name of fieldNames) {
    const el = container.querySelector(`[data-field="${name}"]`)
    if (el) {
      el.scrollIntoView({ block: 'nearest' })
      el.focus({ preventScroll: true })
      return
    }
  }
}

export default function MedicineEditor({ medicine, onClose, onRegistered, onUncertainCreate, onCreationChecked }) {
  const { data, run, t, now } = useApp()
  const [current, setCurrent] = useState(null)
  const [step, setStep] = useState(1)
  const [draft, setDraft] = useState(() => identityDraft(medicine))
  const [stock, setStock] = useState(() => stockDraft(medicine))
  const [wizardSchedule, setWizardSchedule] = useState(() => ({
    times: [],
    dose_quantity: '1',
    dose_unit: 'tablet',
    start_date: new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Kolkata', dateStyle: 'short' }).format(now),
    end_date: '',
    meal_instruction: '',
    instructions: '',
  }))
  const [savedScheduleTimes, setSavedScheduleTimes] = useState([])
  const [photoUploaded, setPhotoUploaded] = useState(false)
  const [verified, setVerified] = useState(false)
  const [file, setFile] = useState(null)
  const [preview, setPreview] = useState('')
  const [photoInput, setPhotoInput] = useState(0)
  const [imageType, setImageType] = useState('front')
  const [primary, setPrimary] = useState(false)
  const [photoConfirmed, setPhotoConfirmed] = useState(false)
  const [schedule, setSchedule] = useState(null)
  const [remove, setRemove] = useState(null)
  const [loadAttempt, setLoadAttempt] = useState(0)
  const [loadError, setLoadError] = useState('')
  const [refreshError, setRefreshError] = useState('')
  const [creationUncertain, setCreationUncertain] = useState(false)
  const [showScanner, setShowScanner] = useState(false)
  const [extraction, setExtraction] = useState(null)
  const [aiAssisted, setAiAssisted] = useState(false)
  const [scanNotice, setScanNotice] = useState('')
  const [scanError, setScanError] = useState('')
  const [fieldErrors, setFieldErrors] = useState({})
  const [dirty, setDirty] = useState(false)
  const [confirmClose, setConfirmClose] = useState(false)
  const { act, pending, error, setError } = useAction()
  const dialogRef = useRef(null)
  const bodyRef = useRef(null)
  const uploadInputRef = useRef(null)
  const wizardId = useId()

  const id = medicine?.id
  const isCreateWizard = !id
  const today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Kolkata', dateStyle: 'short' }).format(now)

  useModal(dialogRef, isCreateWizard)

  useEffect(() => {
    if (!id) return
    let active = true
    service.getMedicine(id).then(result => {
      if (!active) return
      setCurrent(result)
      setDraft(identityDraft(result))
      setStock(stockDraft(result))
    }).catch(failure => { if (active) setLoadError(failure.message) })
    return () => { active = false }
  }, [id, loadAttempt])

  useEffect(() => {
    if (!file || !['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 5 * 1024 * 1024) {
      setPreview('')
      return
    }
    const url = URL.createObjectURL(file)
    setPreview(url)
    return () => URL.revokeObjectURL(url)
  }, [file])

  async function sync(medicineId) {
    try {
      const workspace = await run('refresh')
      const updated = workspace?.medicines.find(item => item.id === medicineId)
      if (updated) setCurrent(updated)
      setRefreshError('')
      return true
    } catch {
      setRefreshError('The workspace could not refresh. Retry the refresh to check the saved data.')
      return false
    }
  }

  const updateDraft = (key, value) => {
    setDirty(true)
    setDraft(latest => ({ ...latest, [key]: value }))
    setFieldErrors(prev => ({ ...prev, [key]: undefined }))
    setVerified(false)
  }
  const updateStock = (key, value) => {
    setDirty(true)
    setStock(latest => ({ ...latest, [key]: value }))
    setFieldErrors(prev => ({ ...prev, [key]: undefined }))
  }
  const updateIngredient = (index, key, value) => {
    setDirty(true)
    setFieldErrors(prev => ({ ...prev, [key]: undefined }))
    updateDraft('ingredients', draft.ingredients.map((ingredient, row) => row === index ? { ...ingredient, [key]: value } : ingredient))
  }

  async function readLabel(image) {
    setVerified(false)
    setExtraction(null)
    setScanNotice('')
    setScanError('')
    setFile(image)
    let extracted
    try { extracted = await service.extract(image) }
    catch (failure) { setScanError(failure.message); return }
    const review = reviewExtraction(draft, extracted)
    if (!review.readable) {
      setScanNotice(extracted?.ambiguous_composition
        ? 'The photo shows an ambiguous label. Photograph one medicine or enter the details manually.'
        : 'No readable label details. Try a clearer photo or enter the details manually.')
      return
    }
    setDirty(true)
    setDraft(review.draft)
    setAiAssisted(true)
    setExtraction(extracted)
    setShowScanner(false)
    setFieldErrors({})
    setScanNotice('Review the scanned details before saving.')
  }

  function requestClose() {
    if (pending) return
    if (dirty && isCreateWizard && !current) setConfirmClose(true)
    else onClose()
  }

  function goToStep(nextStep) {
    if (nextStep > step) {
      if (step === 1) {
        const errs = validateMedicineStep1(draft, { aiAssisted, verified })
        if (Object.keys(errs).length) {
          setFieldErrors(errs)
          focusInvalidField(bodyRef.current, Object.keys(errs))
          return
        }
      }
      if (step === 2) {
        const errs = validateMedicineStep2(wizardSchedule)
        if (Object.keys(errs).length) {
          setFieldErrors(errs)
          focusInvalidField(bodyRef.current, Object.keys(errs))
          return
        }
      }
    }
    setFieldErrors({})
    setError('')
    setStep(nextStep)
    bodyRef.current?.scrollTo({ top: 0 })
    bodyRef.current?.focus({ preventScroll: true })
  }

  async function saveWizardAll() {
    const errs1 = validateMedicineStep1(draft, { aiAssisted, verified })
    const errs2 = validateMedicineStep2(wizardSchedule)
    const errs3 = validateMedicineStep3(stock)
    if (Object.keys(errs1).length) { setStep(1); setFieldErrors(errs1); return }
    if (Object.keys(errs2).length) { setStep(2); setFieldErrors(errs2); return }
    if (Object.keys(errs3).length) { setFieldErrors(errs3); focusInvalidField(bodyRef.current, Object.keys(errs3)); return }

    if (identityFields.some(([key, , limit]) => draft[key].length > limit) ||
        draft.ingredients.some(item => ingredientFields.some(([key, , limit]) => item[key].length > limit))) {
      throw new Error('An extracted field is too long. Shorten it before saving.')
    }

    let saved = current
    if (!saved) {
      const payload = identityPayload(draft, verified, hasManualIdentity(draft))
      const startingStock = stockPayload(stock)
      try {
        saved = await service.createMedicine({ ...payload, ...startingStock, patient_id: data.patient.id })
      } catch (failure) {
        if (ambiguous(failure)) {
          setCreationUncertain(true)
          onUncertainCreate?.()
          throw new Error('Registration may have saved. Check the medicine list before starting another registration.')
        }
        throw failure
      }
      setCurrent(saved)
    }

    for (const timeVal of wizardSchedule.times) {
      if (savedScheduleTimes.includes(timeVal)) continue
      const body = schedulePayload({ ...wizardSchedule, scheduled_time: timeVal })
      await service.createSchedule({ ...body, medicine_id: saved.id })
      setSavedScheduleTimes(prev => [...prev, timeVal])
    }

    if (file && !photoUploaded && (photoConfirmed || verified)) {
      validateScanImage(file)
      await service.uploadMedicineImage(saved.id, file, { imageType: 'front', primary: true, confirmed: true })
      setPhotoUploaded(true)
    }

    const synced = await sync(saved.id)
    if (synced) {
      setDirty(false)
      onRegistered?.()
      if (!onRegistered) onClose()
    }
  }

  // --- Edit mode handlers (existing medicine) ---
  async function saveIdentity() {
    if (aiAssisted && !verified) throw new Error('Confirm that you checked the medicine identity before saving.')
    const payload = identityPayload(draft, verified, !current || hasManualIdentity(identityDraft(current)))
    const previous = identityPayload(identityDraft(current))
    const changes = Object.fromEntries(Object.entries(payload)
      .filter(([key, value]) => JSON.stringify(previous[key]) !== JSON.stringify(value)))
    if (!Object.keys(changes).length) return
    const saved = await service.editMedicine(current.id, changes)
    setCurrent(saved)
    setDraft(identityDraft(saved))
    setVerified(false)
    await sync(saved.id)
  }

  async function saveStock() {
    const saved = await service.updateStock(current.id, stockPayload(stock))
    setCurrent(saved)
    setStock(stockDraft(saved))
    await sync(saved.id)
  }

  async function savePhoto() {
    validateScanImage(file)
    if (!photoConfirmed) throw new Error('Confirm this is the medicine’s packaging.')
    let image
    try {
      image = await service.uploadMedicineImage(current.id, file, { imageType, primary, confirmed: photoConfirmed })
    } catch (failure) {
      if (!ambiguous(failure)) throw failure
      setFile(null)
      setPhotoInput(value => value + 1)
      setPhotoConfirmed(false)
      await sync(current.id)
      throw new Error('Check the refreshed photo list before trying the upload again.')
    }
    setCurrent(latest => ({ ...latest, images: [
      ...latest.images.map(row => image.is_primary ? { ...row, is_primary: false } : row), image,
    ] }))
    setFile(null)
    setPhotoInput(value => value + 1)
    setPhotoConfirmed(false)
    setPrimary(false)
    await sync(current.id)
  }

  async function saveSchedule() {
    const body = schedulePayload(schedule.fields)
    let saved
    if (schedule.id) saved = await service.editSchedule(schedule.id, body)
    else {
      try {
        saved = await service.createSchedule({ ...body, medicine_id: current.id })
      } catch (failure) {
        if (!ambiguous(failure)) throw failure
        setSchedule(null)
        await sync(current.id)
        throw new Error('Check the refreshed schedule list before adding this time again.')
      }
    }
    setCurrent(latest => ({
      ...latest, daily_schedules: [...latest.daily_schedules.filter(row => row.id !== saved.id), saved],
    }))
    setSchedule(null)
    await sync(current.id)
  }

  async function removeItem() {
    if (remove.photo) {
      await service.deleteMedicineImage(current.id, remove.id)
      setCurrent(latest => ({ ...latest, images: latest.images.filter(image => image.id !== remove.id) }))
    } else {
      const saved = await service.archiveSchedule(remove.id)
      setCurrent(latest => ({
        ...latest, daily_schedules: latest.daily_schedules.map(row => row.id === saved.id ? saved : row),
      }))
      if (schedule?.id === saved.id) setSchedule(null)
    }
    await sync(current.id)
  }

  function submit(work) {
    return event => { event.preventDefault(); return act(work) }
  }

  // --- CREATE WIZARD (3-step guided workflow) ---
  if (isCreateWizard) {
    const primaryIng = draft.ingredients[0] ?? blankIngredient()
    const estimatedDays = estimateRemainingDays(stock, wizardSchedule)
    const stockUnitLabel = stock.stock_unit ? pluralUnit(stock.stock_quantity || 2, stock.stock_unit) : ''
    const thresholdUnitLabel = stock.stock_unit ? pluralUnit(stock.low_stock_threshold || 2, stock.stock_unit) : ''

    return <>
      <dialog ref={dialogRef} className="glass sheet wizard-sheet" aria-label={t('Add medicine')}
        onCancel={event => { event.preventDefault(); requestClose() }}>
        <div className="sheet-inner">
          <header className="wizard-header">
            <div className="spread">
              <div>
                <h2>{t('Add medicine')}</h2>
                <small id={`${wizardId}-step`}>{data.patient?.name} · {t('Step {step} of 3').replace('{step}', step)}</small>
              </div>
              <Button variant="soft" className="icon-button" aria-label={t('Close')} onClick={requestClose}><X /></Button>
            </div>
            <div className="wizard-progress" role="progressbar" aria-labelledby={`${wizardId}-step`} aria-valuenow={step} aria-valuemin={1} aria-valuemax={3}>
              <span className={step >= 1 ? 'active' : ''} />
              <span className={step >= 2 ? 'active' : ''} />
              <span className={step >= 3 ? 'active' : ''} />
            </div>
          </header>

          <div ref={bodyRef} className="sheet-body wizard-body" role="region" aria-labelledby={`${wizardId}-step`} tabIndex={0}>
            {step === 1 && <>
              <section className="ai-hero-card">
                <div>
                  <h3>{t('Add medicine from a photo')}</h3>
                  <small>{t('Scan the medicine packaging to fill in its details.')}</small>
                </div>
                <div className="actions">
                  <Button variant="primary" disabled={pending} onClick={() => { setShowScanner(open => !open); setScanError('') }}>
                    <Camera size={17} />{t(showScanner ? 'Hide label scanner' : 'Scan medicine label')}
                  </Button>
                  <Button variant="soft" disabled={pending} onClick={() => uploadInputRef.current?.click()}>
                    <Upload size={17} />{t('Upload a photo')}
                  </Button>
                  <input ref={uploadInputRef} type="file" accept={scanImageTypes} hidden onChange={event => {
                    const chosen = event.target.files?.[0]
                    if (chosen) act(() => readLabel(chosen))
                  }} />
                </div>
                {showScanner && <ScannerCamera onScan={image => act(() => readLabel(image))} onPhoto={image => {
                  setFile(image); setPhotoConfirmed(false); setVerified(false); setExtraction(null); setScanNotice(''); setScanError('')
                }} busy={pending} />}
                {pending && showScanner && <p role="status">{t('Reading label…')}</p>}
                {preview && !showScanner && <div className="media-row">
                  <PhotoTile medicine={{ name: draft.brand_name || 'Photo', photo: preview }} />
                  <div className="actions">
                    <Button variant="soft" disabled={pending} onClick={() => { setShowScanner(true); setScanError('') }}>{t('Retake')}</Button>
                    {!aiAssisted && <Button variant="soft" disabled={pending} onClick={() => act(() => readLabel(file))}>{t('Use photo')}</Button>}
                  </div>
                </div>}
                <Notice>{t(scanError)}</Notice>
                <Notice>{t(scanNotice)}</Notice>
                {extraction && <PrintedEvidence identity={extraction} />}
              </section>

              <div className="divider-label">{t('or enter manually')}</div>

              <label>
                <FieldLabel label="Medicine name" required />
                <input data-field="brand_name" value={draft.brand_name} maxLength={250}
                  placeholder={t('e.g. Dolo 650')} aria-invalid={Boolean(fieldErrors.brand_name)}
                  onChange={event => updateDraft('brand_name', event.target.value)} />
                <span className="field-hint">{t('Enter the name printed on the packaging.')}</span>
                {fieldErrors.brand_name && <span className="field-error-text" role="alert">{t(fieldErrors.brand_name)}</span>}
              </label>

              <div className="strength-fields">
                <label>
                  <FieldLabel label="Strength" required />
                  <input data-field="strength" value={primaryIng.strength} maxLength={60} inputMode="decimal"
                    placeholder={t('e.g. 650')} aria-invalid={Boolean(fieldErrors.strength)}
                    aria-describedby={`${wizardId}-strength-hint${fieldErrors.strength ? ` ${wizardId}-strength-error` : ''}`}
                    onChange={event => updateIngredient(0, 'strength', event.target.value)} />
                  <span>
                    <span id={`${wizardId}-strength-hint`} className="field-hint">{t('Enter the strength printed on the medicine label.')}</span>
                    {fieldErrors.strength && <span id={`${wizardId}-strength-error`} className="field-error-text" role="alert">{t(fieldErrors.strength)}</span>}
                  </span>
                </label>

                <label>
                  <FieldLabel label="Strength unit" required />
                  <select data-field="unit" value={primaryIng.unit} aria-invalid={Boolean(fieldErrors.unit)}
                    aria-describedby={fieldErrors.unit ? `${wizardId}-unit-error` : undefined}
                    onChange={event => updateIngredient(0, 'unit', event.target.value)}>
                    <option value="">{t('Choose a unit')}</option>
                    {optionListWithValue(STRENGTH_UNITS, primaryIng.unit).map(u => <option key={u} value={u}>{u}</option>)}
                  </select>
                  {fieldErrors.unit && <span id={`${wizardId}-unit-error`} className="field-error-text" role="alert">{t(fieldErrors.unit)}</span>}
                </label>
              </div>

              <label>
                <FieldLabel label="Medicine form" optional />
                <select data-field="formulation" value={draft.formulation}
                  onChange={event => updateDraft('formulation', event.target.value)}>
                  <option value="">{t('Select form')}</option>
                  {optionListWithValue(FORMULATIONS, draft.formulation).map(f => <option key={f} value={f}>{t(f)}</option>)}
                </select>
              </label>

              <details className="stack">
                <summary className="spread"><span>{t('Additional medicine details')}</span><ChevronDown size={18} aria-hidden /></summary>
                <div className="form-stack">
                  <label>
                    <FieldLabel label="Generic name" optional />
                    <input value={draft.generic_label} maxLength={250} placeholder={t('e.g. Paracetamol')}
                      onChange={event => updateDraft('generic_label', event.target.value)} />
                  </label>
                  <label>
                    <FieldLabel label="Manufacturer" optional />
                    <input value={draft.manufacturer} maxLength={250} placeholder={t('Company printed on the packaging')}
                      onChange={event => updateDraft('manufacturer', event.target.value)} />
                  </label>
                  <label>
                    <FieldLabel label="Composition" optional />
                    <input value={draft.composition_text} maxLength={4000} placeholder={t('Ingredients listed on the packaging')}
                      onChange={event => updateDraft('composition_text', event.target.value)} />
                  </label>
                  <fieldset className="stack">
                    <legend>{t('Active ingredients')}</legend>
                    {draft.ingredients.map((ingredient, index) => <div className="ai-hero-card" key={index}>
                      <div className="spread"><strong>{t('Ingredient')} {index + 1}</strong>
                        {draft.ingredients.length > 1 && <Button className="icon-button" variant="soft" aria-label={t('Remove ingredient') + ' ' + (index + 1)}
                          onClick={() => updateDraft('ingredients', draft.ingredients.filter((_, row) => row !== index))}><X size={16} /></Button>}
                      </div>
                      <label><FieldLabel label="Ingredient" /><input value={ingredient.name} maxLength={250} placeholder={t('e.g. Paracetamol')}
                        onChange={event => updateIngredient(index, 'name', event.target.value)} /></label>
                      <div className="form-pair">
                        <label><FieldLabel label="Strength" /><input value={ingredient.strength} maxLength={60} inputMode="decimal"
                          onChange={event => updateIngredient(index, 'strength', event.target.value)} /></label>
                        <label><FieldLabel label="Unit" /><select value={ingredient.unit}
                          onChange={event => updateIngredient(index, 'unit', event.target.value)}>
                          <option value="">{t('Choose a unit')}</option>
                          {optionListWithValue(STRENGTH_UNITS, ingredient.unit).map(u => <option key={u} value={u}>{u}</option>)}
                        </select></label>
                      </div>
                      <label><FieldLabel label="Salt" optional /><input value={ingredient.salt} maxLength={250} placeholder={t('As printed on the label')}
                        onChange={event => updateIngredient(index, 'salt', event.target.value)} /></label>
                      <label><FieldLabel label="Release" optional /><select value={ingredient.release_type}
                        onChange={event => updateIngredient(index, 'release_type', event.target.value)}>
                        <option value="">{t('Select the release type shown on the packaging')}</option>
                        {optionListWithValue(RELEASE_TYPES, ingredient.release_type).map(r => <option key={r} value={r}>{t(r)}</option>)}
                      </select></label>
                    </div>)}
                    <Button variant="soft" disabled={draft.ingredients.length >= 40}
                      onClick={() => updateDraft('ingredients', [...draft.ingredients, blankIngredient()])}>
                      <Plus size={17} />{t('Add another ingredient')}
                    </Button>
                  </fieldset>
                </div>
              </details>

              <label className="toggle">
                <input data-field="verified" type="checkbox" checked={verified} onChange={event => {
                  setVerified(event.target.checked)
                  setFieldErrors(prev => ({ ...prev, verified: undefined }))
                }} />
                <span>{t('I have checked these details against the medicine packaging.')}</span>
              </label>
              {fieldErrors.verified && <span className="field-error-text" role="alert">{t(fieldErrors.verified)}</span>}
            </>}

            {step === 2 && <>
              <div>
                <h3>{t('When should this medicine be taken?')}</h3>
                <p className="field-hint">{t('Enter the schedule exactly as prescribed by the doctor.')}</p>
              </div>

              <div className="form-pair">
                <label>
                  <FieldLabel label="Quantity per dose" required={wizardSchedule.times.length > 0} />
                  <input data-field="dose_quantity" type="text" inputMode="decimal" placeholder={t('e.g. 1')}
                    value={wizardSchedule.dose_quantity} aria-invalid={Boolean(fieldErrors.dose_quantity)}
                    onChange={event => {
                      setDirty(true)
                      setWizardSchedule(s => ({ ...s, dose_quantity: event.target.value }))
                      setFieldErrors(prev => ({ ...prev, dose_quantity: undefined }))
                    }} />
                  {fieldErrors.dose_quantity && <span className="field-error-text" role="alert">{t(fieldErrors.dose_quantity)}</span>}
                </label>

                <label>
                  <FieldLabel label="Dose unit" required={wizardSchedule.times.length > 0} />
                  <select data-field="dose_unit" value={wizardSchedule.dose_unit} aria-invalid={Boolean(fieldErrors.dose_unit)}
                    onChange={event => {
                      setDirty(true)
                      setWizardSchedule(s => ({ ...s, dose_unit: event.target.value }))
                      setFieldErrors(prev => ({ ...prev, dose_unit: undefined }))
                    }}>
                    <option value="">{t('Choose a unit')}</option>
                    {optionListWithValue(DOSE_UNITS, wizardSchedule.dose_unit).map(u => <option key={u} value={u}>{t(u)}</option>)}
                  </select>
                  {fieldErrors.dose_unit && <span className="field-error-text" role="alert">{t(fieldErrors.dose_unit)}</span>}
                </label>
              </div>

              <fieldset className="stack">
                <legend>{t('Reminder time')}</legend>
                {wizardSchedule.times.map((timeVal, index) => <div className="schedule-input" key={index}>
                  <input data-field={index === 0 ? 'times' : undefined} type="time" value={timeVal}
                    aria-label={t('Reminder time') + ' ' + (index + 1)}
                    onChange={event => {
                      setDirty(true)
                      const next = event.target.value
                      setWizardSchedule(s => ({ ...s, times: s.times.map((v, i) => i === index ? next : v) }))
                      setFieldErrors(prev => ({ ...prev, times: undefined }))
                    }} />
                  <Button className="icon-button" variant="soft" aria-label={t('Remove time') + ' ' + (index + 1)}
                    onClick={() => setWizardSchedule(s => ({ ...s, times: s.times.filter((_, i) => i !== index) }))}>
                    <X size={17} />
                  </Button>
                </div>)}
                {fieldErrors.times && <span className="field-error-text" role="alert">{t(fieldErrors.times)}</span>}
                <Button variant="soft" onClick={() => {
                  setDirty(true)
                  setWizardSchedule(s => ({ ...s, times: [...s.times, ''] }))
                }}><Plus size={17} aria-hidden />{t('Add another time')}</Button>
              </fieldset>

              <div className="form-pair">
                <label>
                  <FieldLabel label="Start date" required={wizardSchedule.times.length > 0} />
                  <input data-field="start_date" type="date" value={wizardSchedule.start_date}
                    onChange={event => setWizardSchedule(s => ({ ...s, start_date: event.target.value }))} />
                  {fieldErrors.start_date && <span className="field-error-text" role="alert">{t(fieldErrors.start_date)}</span>}
                </label>
                <label>
                  <FieldLabel label="End date" optional />
                  <input data-field="end_date" type="date" min={wizardSchedule.start_date || undefined} value={wizardSchedule.end_date}
                    aria-invalid={Boolean(fieldErrors.end_date)}
                    onChange={event => {
                      setWizardSchedule(s => ({ ...s, end_date: event.target.value }))
                      setFieldErrors(prev => ({ ...prev, end_date: undefined }))
                    }} />
                  {fieldErrors.end_date && <span className="field-error-text" role="alert">{t(fieldErrors.end_date)}</span>}
                </label>
              </div>

              <label>
                <FieldLabel label="Meal instructions" optional />
                <input value={wizardSchedule.meal_instruction} maxLength={120} placeholder={t('e.g. After food')}
                  onChange={event => setWizardSchedule(s => ({ ...s, meal_instruction: event.target.value }))} />
              </label>

              {wizardSchedule.times.some(Boolean) && <GlassCard>
                <strong>{t('Schedule preview')}</strong>
                <p>{wizardSchedule.dose_quantity} {pluralUnit(wizardSchedule.dose_quantity, wizardSchedule.dose_unit)} · {wizardSchedule.times.filter(Boolean).map(formatDisplayTime).join(', ')}</p>
              </GlassCard>}
            </>}

            {step === 3 && <>
              <div>
                <h3>{t('How much medicine is left?')}</h3>
                <p className="field-hint">{t("We'll remind you before the medicine runs out.")}</p>
              </div>

              <label>
                <FieldLabel label="Stock unit" optional />
                <select data-field="stock_unit" value={stock.stock_unit} aria-invalid={Boolean(fieldErrors.stock_unit)}
                  onChange={event => updateStock('stock_unit', event.target.value)}>
                  <option value="">{t('Choose a unit')}</option>
                  {optionListWithValue(STOCK_UNITS, stock.stock_unit).map(u => <option key={u} value={u}>{t(u)}</option>)}
                </select>
                {fieldErrors.stock_unit && <span className="field-error-text" role="alert">{t(fieldErrors.stock_unit)}</span>}
              </label>

              <label>
                <FieldLabel label="Available quantity" optional />
                <div className="unit-input-row">
                  <input data-field="stock_quantity" inputMode="decimal" placeholder={t('e.g. 20')}
                    value={stock.stock_quantity} aria-invalid={Boolean(fieldErrors.stock_quantity)}
                    onChange={event => updateStock('stock_quantity', event.target.value)} />
                  {stockUnitLabel && <span className="unit-badge">{stockUnitLabel}</span>}
                </div>
                {fieldErrors.stock_quantity && <span className="field-error-text" role="alert">{t(fieldErrors.stock_quantity)}</span>}
              </label>

              <label>
                <FieldLabel label="Refill alert threshold" optional />
                <div className="unit-input-row">
                  <input data-field="low_stock_threshold" inputMode="decimal" placeholder={t('e.g. 5')}
                    value={stock.low_stock_threshold} aria-invalid={Boolean(fieldErrors.low_stock_threshold)}
                    onChange={event => updateStock('low_stock_threshold', event.target.value)} />
                  {thresholdUnitLabel && <span className="unit-badge">{thresholdUnitLabel}</span>}
                </div>
                <span className="field-hint">{t('Notify me when this quantity is remaining.')}</span>
                {fieldErrors.low_stock_threshold && <span className="field-error-text" role="alert">{t(fieldErrors.low_stock_threshold)}</span>}
              </label>

              {estimatedDays !== null && <Notice>
                {t('Estimated supply')}: {estimatedDays} {pluralUnit(estimatedDays, t('day'), t('days'))}
              </Notice>}

              <GlassCard className="stack">
                <div className="spread">
                  <strong>{t('Review details')}</strong>
                  <Button variant="soft" onClick={() => goToStep(1)}>{t('Edit')}</Button>
                </div>
                {preview && <PhotoTile medicine={{ name: draft.brand_name, photo: preview }} />}
                <div className="review-list">
                  <div className="review-item"><span>{t('Patient')}</span><strong>{data.patient?.name}</strong></div>
                  <div className="review-item"><span>{t('Medicine name')}</span><strong>{draft.brand_name || draft.generic_label}</strong></div>
                  <div className="review-item"><span>{t('Strength')}</span><strong>{[primaryIng.strength, primaryIng.unit, draft.formulation].filter(Boolean).join(' ') || '—'}</strong></div>
                  <div className="review-item"><span>{t('Dose')}</span><strong>{wizardSchedule.times.length ? `${wizardSchedule.dose_quantity} ${pluralUnit(wizardSchedule.dose_quantity, wizardSchedule.dose_unit)}` : t('No reminder time added')}</strong></div>
                  {wizardSchedule.times.length > 0 && <>
                    <div className="review-item"><span>{t('Scheduled times')}</span><strong>{wizardSchedule.times.filter(Boolean).map(formatDisplayTime).join(', ')}</strong></div>
                    <div className="review-item"><span>{t('Dates')}</span><strong>{wizardSchedule.start_date}{wizardSchedule.end_date ? ` – ${wizardSchedule.end_date}` : ''}</strong></div>
                  </>}
                  <div className="review-item"><span>{t('Available stock')}</span><strong>{stock.stock_quantity ? `${stock.stock_quantity} ${stockUnitLabel}` : t('Stock not tracked')}</strong></div>
                  {stock.low_stock_threshold && <div className="review-item"><span>{t('Refill alert')}</span><strong>{stock.low_stock_threshold} {thresholdUnitLabel}</strong></div>}
                </div>
              </GlassCard>
            </>}

            <Notice>{t(error)}</Notice>
            <Notice>{t(refreshError)}</Notice>
            {creationUncertain && <Button variant="soft" disabled={pending} onClick={() => act(async () => {
              if (await sync()) { onCreationChecked?.(); onClose() }
            })}>{t('Check medicine list')}</Button>}
          </div>

          <footer className="wizard-footer">
            {step > 1 ? <Button variant="soft" disabled={pending} onClick={() => goToStep(step - 1)}>{t('Back')}</Button>
              : <Button variant="soft" disabled={pending} onClick={requestClose}>{t('Cancel')}</Button>}
            {step < 3
              ? <Button disabled={pending} onClick={() => goToStep(step + 1)}>{t('Continue')}</Button>
              : <Button disabled={pending || creationUncertain} onClick={() => act(saveWizardAll)}>
                  {pending ? t('Saving…') : t('Save medicine')}
                </Button>}
          </footer>
        </div>
      </dialog>
      {confirmClose && <Confirm title={t('Discard unsaved changes?')} onClose={() => setConfirmClose(false)}
        onConfirm={() => { setConfirmClose(false); onClose() }} />}
    </>
  }

  // --- EDIT EXISTING MEDICINE ---
  return <Sheet title={t('Edit medicine')} onClose={() => { if (!pending) onClose() }}>
    {id && !current ? loadError ? <>
      <Notice>{t(loadError)}</Notice>
      <Button variant="soft" onClick={() => { setLoadError(''); setLoadAttempt(value => value + 1) }}>{t('Retry')}</Button>
    </> : <p role="status">{t('Loading medicine…')}</p> : <>
      <form className="form-stack" onSubmit={submit(saveIdentity)}>
        <fieldset className="form-stack" disabled={pending}>
          <label><FieldLabel label="Medicine name" required /><input value={draft.brand_name} maxLength={250} onChange={event => updateDraft('brand_name', event.target.value)} /></label>
          <label><FieldLabel label="Medicine form" /><select value={draft.formulation} onChange={event => updateDraft('formulation', event.target.value)}>
            <option value="">{t('Select form')}</option>
            {optionListWithValue(FORMULATIONS, draft.formulation).map(f => <option key={f} value={f}>{t(f)}</option>)}
          </select></label>
          <details className="stack">
            <summary>{t('Additional medicine details')}</summary>
            <div className="form-stack">
              <label><FieldLabel label="Generic name" /><input value={draft.generic_label} maxLength={250} onChange={event => updateDraft('generic_label', event.target.value)} /></label>
              <label><FieldLabel label="Manufacturer" /><input value={draft.manufacturer} maxLength={250} onChange={event => updateDraft('manufacturer', event.target.value)} /></label>
              <label><FieldLabel label="Composition" /><input maxLength={4000} value={draft.composition_text} onChange={event => updateDraft('composition_text', event.target.value)} /></label>
              <fieldset className="stack"><legend>{t('Active ingredients')}</legend>
                {draft.ingredients.map((ingredient, index) => <div className="ai-hero-card" key={index}>
                  <label><FieldLabel label="Ingredient" /><input value={ingredient.name} maxLength={250} onChange={event => updateIngredient(index, 'name', event.target.value)} /></label>
                  <div className="form-pair">
                    <label><FieldLabel label="Strength" /><input value={ingredient.strength} maxLength={60} onChange={event => updateIngredient(index, 'strength', event.target.value)} /></label>
                    <label><FieldLabel label="Unit" /><select value={ingredient.unit} onChange={event => updateIngredient(index, 'unit', event.target.value)}>
                      <option value="">{t('Choose a unit')}</option>
                      {optionListWithValue(STRENGTH_UNITS, ingredient.unit).map(u => <option key={u} value={u}>{u}</option>)}
                    </select></label>
                  </div>
                  <label><FieldLabel label="Salt" /><input value={ingredient.salt} maxLength={250} onChange={event => updateIngredient(index, 'salt', event.target.value)} /></label>
                  <label><FieldLabel label="Release" /><select value={ingredient.release_type} onChange={event => updateIngredient(index, 'release_type', event.target.value)}>
                    <option value="">{t('Select the release type shown on the packaging')}</option>
                    {optionListWithValue(RELEASE_TYPES, ingredient.release_type).map(r => <option key={r} value={r}>{t(r)}</option>)}
                  </select></label>
                </div>)}
                <Button variant="soft" disabled={draft.ingredients.length >= 40} onClick={() => updateDraft('ingredients', [...draft.ingredients, blankIngredient()])}>
                  <Plus size={17} />{t('Add another ingredient')}
                </Button>
              </fieldset>
            </div>
          </details>
          <label className="toggle"><input type="checkbox" checked={verified} onChange={event => setVerified(event.target.checked)} />{t('I have checked these details against the medicine packaging.')}</label>
          <Button type="submit" disabled={pending}>{t('Save medicine')}</Button>
        </fieldset>
      </form>
      <form className="form-stack" onSubmit={submit(saveStock)}>
        <fieldset className="form-stack" disabled={pending}><legend>{t('Stock')}</legend>
          <label><FieldLabel label="Stock unit" /><select value={stock.stock_unit} onChange={event => updateStock('stock_unit', event.target.value)}>
            <option value="">{t('Choose a unit')}</option>
            {optionListWithValue(STOCK_UNITS, stock.stock_unit).map(u => <option key={u} value={u}>{t(u)}</option>)}
          </select></label>
          <div className="form-pair">
            <label><FieldLabel label="Available quantity" /><input inputMode="decimal" value={stock.stock_quantity} onChange={event => updateStock('stock_quantity', event.target.value)} /></label>
            <label><FieldLabel label="Refill alert threshold" /><input inputMode="decimal" value={stock.low_stock_threshold} onChange={event => updateStock('low_stock_threshold', event.target.value)} /></label>
          </div>
          <Button type="submit">{t('Save stock')}</Button>
        </fieldset>
      </form>
      <form className="form-stack" onSubmit={submit(savePhoto)}>
        <fieldset className="form-stack" disabled={pending}><legend>{t('Reference photographs')}</legend>
          {current.images.map(image => <div className="media-row" key={image.id}>
            <ReferencePhoto medicine={current} reference={image} showRetry />
            <div><strong>{t(image.image_type === 'front' ? 'Front' : image.image_type === 'back' ? 'Back of package' : 'Other')}</strong>
              {image.is_primary && <small>{t('Primary photo')}</small>}</div>
            <Button variant="soft" onClick={() => setRemove({ id: image.id, photo: true })}>{t('Delete photo')}</Button>
          </div>)}
          <label>{t('Reference photograph')}<input key={photoInput} type="file" accept={scanImageTypes} required={!file}
            onChange={event => { setFile(event.target.files[0] ?? null); setPhotoConfirmed(false) }} /></label>
          {preview && <PhotoTile medicine={{ name: current.name, photo: preview }} />}
          <label>{t('Photo type')}<select value={imageType} onChange={event => setImageType(event.target.value)}>
            <option value="front">{t('Front')}</option><option value="back">{t('Back of package')}</option><option value="other">{t('Other')}</option>
          </select></label>
          <label className="toggle"><input type="checkbox" checked={primary} onChange={event => setPrimary(event.target.checked)} />{t('Set as primary photo')}</label>
          <label className="toggle"><input type="checkbox" required checked={photoConfirmed} onChange={event => setPhotoConfirmed(event.target.checked)} />{t('I confirm this photo shows the medicine’s packaging.')}</label>
          <Button type="submit" disabled={!file}>{t('Upload photo')}</Button>
        </fieldset>
      </form>
      <section className="stack">
        <h2>{t('Daily schedule')}</h2>
        {current.daily_schedules.filter(row => row.is_active).map(row => <div className="spread" key={row.id}>
          <div><strong>{formatDisplayTime(row.scheduled_time.slice(0, 5))}</strong><small>{row.dose_quantity} {pluralUnit(row.dose_quantity, row.dose_unit)} · {row.start_date}{row.end_date ? ' – ' + row.end_date : ''}</small></div>
          <div className="actions"><Button variant="soft" disabled={pending} onClick={() => setSchedule({ id: row.id, fields: scheduleDraft(row, today) })}>{t('Edit')}</Button>
            <Button variant="soft" disabled={pending} onClick={() => setRemove({ id: row.id, photo: false })}>{t('Discontinue')}</Button></div>
        </div>)}
        {schedule ? <form className="form-stack" onSubmit={submit(saveSchedule)}>
          <fieldset className="form-stack" disabled={pending}>
            <div className="form-pair">
              <label><FieldLabel label="Reminder time" required /><input type="time" required value={schedule.fields.scheduled_time}
                onChange={event => setSchedule({ ...schedule, fields: { ...schedule.fields, scheduled_time: event.target.value } })} /></label>
              <label><FieldLabel label="Quantity per dose" required /><input inputMode="decimal" required value={schedule.fields.dose_quantity}
                onChange={event => setSchedule({ ...schedule, fields: { ...schedule.fields, dose_quantity: event.target.value } })} /></label>
              <label><FieldLabel label="Dose unit" required /><select required value={schedule.fields.dose_unit}
                onChange={event => setSchedule({ ...schedule, fields: { ...schedule.fields, dose_unit: event.target.value } })}>
                <option value="">{t('Choose a unit')}</option>
                {optionListWithValue(DOSE_UNITS, schedule.fields.dose_unit).map(u => <option key={u} value={u}>{t(u)}</option>)}
              </select></label>
              <label><FieldLabel label="Start date" required /><input type="date" required value={schedule.fields.start_date}
                onChange={event => setSchedule({ ...schedule, fields: { ...schedule.fields, start_date: event.target.value } })} /></label>
              <label><FieldLabel label="End date" optional /><input type="date" min={schedule.fields.start_date} value={schedule.fields.end_date}
                onChange={event => setSchedule({ ...schedule, fields: { ...schedule.fields, end_date: event.target.value } })} /></label>
              <label><FieldLabel label="Meal instructions" optional /><input maxLength={120} value={schedule.fields.meal_instruction}
                onChange={event => setSchedule({ ...schedule, fields: { ...schedule.fields, meal_instruction: event.target.value } })} /></label>
            </div>
            <div className="actions"><Button type="submit">{t('Save schedule')}</Button>
              <Button variant="soft" onClick={() => setSchedule(null)}>{t('Cancel')}</Button></div>
          </fieldset>
        </form> : <div><Button variant="soft" disabled={pending} onClick={() => setSchedule({ id: null, fields: scheduleDraft(null, today) })}><Plus size={17} aria-hidden />{t('Add another time')}</Button></div>}
      </section>
      <Notice>{t(error)}</Notice>
      <Notice>{t(refreshError)}</Notice>
    </>}
    {remove && <Confirm title={t(remove.photo ? 'Delete this reference photo?' : 'Discontinue this schedule?')}
      onClose={() => setRemove(null)} onConfirm={removeItem} />}
  </Sheet>
}
