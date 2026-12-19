import React, { useEffect, useState } from 'react'
import { Plus, X } from 'lucide-react'
import { Button, Confirm, Notice, PhotoTile, Sheet, useAction } from '../components/ui.jsx'
import ReferencePhoto from '../components/ReferencePhoto.jsx'
import ScannerCamera from '../components/ScannerCamera.jsx'
import {
  blankIngredient, hasManualIdentity, identityDraft, identityPayload, scheduleDraft, schedulePayload, stockDraft, stockPayload,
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
const stockFields = [
  ['stock_quantity', 'Stock quantity', 16], ['stock_unit', 'Stock unit', 60],
  ['low_stock_threshold', 'Low-stock threshold', 16],
]
const scheduleFields = [
  ['scheduled_time', 'Daily time', 'time'], ['dose_quantity', 'Units per dose', 'text', 16],
  ['dose_unit', 'Dose unit', 'text', 60], ['start_date', 'Start date', 'date'],
  ['end_date', 'End date', 'date'], ['meal_instruction', 'Meal instructions', 'text', 120],
  ['instructions', 'Notes', 'text', 4000],
]
const ambiguous = error => !error.status || error.status >= 500

function TextFields({ fields, values, change, numeric = [] }) {
  const { t } = useApp()
  return fields.map(([key, title, length]) => <label key={key}>{t(title)}
    <input value={values[key]} maxLength={length} inputMode={numeric.includes(key) ? 'decimal' : undefined}
      onChange={event => change(key, event.target.value)} />
  </label>)
}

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

export default function MedicineEditor({ medicine, onClose, onRegistered, onUncertainCreate, onCreationChecked }) {
  const { data, run, t, now } = useApp()
  const [current, setCurrent] = useState(null)
  const [draft, setDraft] = useState(() => identityDraft(medicine))
  const [stock, setStock] = useState(() => stockDraft(medicine))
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
  const { act, pending, error } = useAction()
  const id = medicine?.id
  const today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Kolkata', dateStyle: 'short' }).format(now)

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
    setDraft(latest => ({ ...latest, [key]: value }))
    setVerified(false)
  }
  const updateStock = (key, value) => setStock(latest => ({ ...latest, [key]: value }))
  const updateIngredient = (index, key, value) => updateDraft('ingredients',
    draft.ingredients.map((ingredient, row) => row === index ? { ...ingredient, [key]: value } : ingredient))

  async function readLabel(image) {
    setVerified(false)
    setExtraction(null)
    setScanNotice('')
    setScanError('')
    let extracted
    try { extracted = await service.extract(image) }
    catch (failure) { setScanError(failure.message); return }
    const review = reviewExtraction(draft, extracted)
    if (!review.readable) {
      setScanNotice(extracted?.ambiguous_composition ? 'The photo shows an ambiguous label. Photograph one medicine or enter the details manually.' :
        'No readable label details. Try a clearer photo or enter the details manually.')
      return
    }
    setDraft(review.draft)
    setAiAssisted(true)
    setExtraction(extracted)
    setShowScanner(false)
    setScanNotice('Review the extracted details against the packaging. Correct any errors and fill in missing fields.')
  }

  async function saveIdentity(continueEditing) {
    if (aiAssisted && !verified) throw new Error('Confirm that you checked the medicine identity before saving.')
    if (identityFields.some(([key, , limit]) => draft[key].length > limit) ||
        draft.ingredients.some(item => ingredientFields.some(([key, , limit]) => item[key].length > limit))) {
      throw new Error('An extracted field is too long. Shorten it before saving.')
    }
    const payload = identityPayload(draft, verified, !current || hasManualIdentity(identityDraft(current)))
    let saved
    if (current) {
      const previous = identityPayload(identityDraft(current))
      const changes = Object.fromEntries(Object.entries(payload)
        .filter(([key, value]) => JSON.stringify(previous[key]) !== JSON.stringify(value)))
      if (!Object.keys(changes).length) return
      saved = await service.editMedicine(current.id, changes)
    } else {
      const startingStock = stockPayload(stock)
      try {
        saved = await service.createMedicine({ ...payload, ...startingStock, patient_id: data.patient.id })
      } catch (failure) {
        if (ambiguous(failure)) {
          setCreationUncertain(true)
          onUncertainCreate()
          throw new Error('Registration may have saved. Check the medicine list before starting another registration.')
        }
        throw failure
      }
      setStock(stockDraft(saved))
    }
    setCurrent(saved)
    setDraft(identityDraft(saved))
    setVerified(false)
    setExtraction(null)
    setAiAssisted(false)
    setScanNotice('')
    const synced = await sync(saved.id)
    if (synced && !current && !continueEditing) onRegistered?.()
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

  return <Sheet title={t(id || current ? 'Edit medicine' : 'Register medicine')} onClose={() => { if (!pending) onClose() }}>
    {id && !current ? loadError ? <>
      <Notice>{loadError}</Notice>
      <Button variant="soft" onClick={() => { setLoadError(''); setLoadAttempt(value => value + 1) }}>{t('Retry')}</Button>
    </> : <p role="status">{t('Loading medicine…')}</p> : <>
      {!current && !creationUncertain && <section className="stack">
        <Button variant="soft" disabled={pending} aria-expanded={showScanner} onClick={() => {
          setShowScanner(open => !open); setScanError('')
        }}>{t(showScanner ? 'Hide label scanner' : 'Scan medicine label')}</Button>
        {showScanner && <>
          <p>{t('Scanning fills the form with readable label details. You can also enter the details manually.')}</p>
          <ScannerCamera onScan={image => act(() => readLabel(image))} onPhoto={image => {
            setFile(image); setPhotoConfirmed(false); setVerified(false); setExtraction(null); setScanNotice(''); setScanError('')
          }} busy={pending} />
        </>}
        <Notice>{t(scanError)}</Notice>
        <Notice>{t(scanNotice)}</Notice>
        {extraction && !showScanner && preview && <div className="glass camera-preview"><img src={preview} alt={t('Medicine packaging photo')} /></div>}
        {extraction && <PrintedEvidence identity={extraction} />}
      </section>}
      <form className="form-stack" onSubmit={event => {
        const continueEditing = event.nativeEvent.submitter?.value === 'continue'
        return submit(() => saveIdentity(continueEditing))(event)
      }}>
        <fieldset className="form-stack" disabled={pending || creationUncertain}>
          {!current && !aiAssisted && <small>{t('Only a medicine name and strength are required for manual entry.')}</small>}
          <div className="form-pair"><TextFields fields={identityFields} values={draft} change={updateDraft} /></div>
          <label>{t('Composition')}<input maxLength={4000} value={draft.composition_text} onChange={event => updateDraft('composition_text', event.target.value)} /></label>
          <fieldset><legend>{t('Active ingredients')}</legend>
            {draft.ingredients.map((ingredient, index) => <div className="stack" key={index}>
              <div className="ingredient-grid"><TextFields fields={ingredientFields.slice(0, 3)} values={ingredient} change={(key, value) => updateIngredient(index, key, value)} /></div>
              <div className="form-pair"><TextFields fields={ingredientFields.slice(3)} values={ingredient} change={(key, value) => updateIngredient(index, key, value)} /></div>
              {draft.ingredients.length > 1 && <Button className="icon-button" variant="soft" aria-label={t('Remove ingredient') + ' ' + (index + 1)}
                onClick={() => updateDraft('ingredients', draft.ingredients.filter((_, row) => row !== index))}><X size={17} /></Button>}
            </div>)}
            <Button variant="soft" disabled={draft.ingredients.length >= 40} onClick={() => updateDraft('ingredients', [...draft.ingredients, blankIngredient()])}><Plus size={17} />{t('Add ingredient')}</Button>
          </fieldset>
          {current && <small>{t(current.identity_status === 'confirmed' ? 'Identity confirmed' : 'Identity unconfirmed')}</small>}
          <label className="toggle"><input type="checkbox" required={aiAssisted} checked={verified} onChange={event => setVerified(event.target.checked)} />{t('I checked the medicine identity against the packaging.')}</label>
          {!current && <div className="form-pair"><TextFields fields={stockFields} values={stock} change={updateStock} numeric={['stock_quantity', 'low_stock_threshold']} /></div>}
          <Button type="submit" disabled={pending || creationUncertain}>{t(current || onRegistered ? 'Save medicine' : 'Save medicine and continue')}</Button>
          {!current && onRegistered && file && <Button type="submit" variant="soft" value="continue">{t('Save medicine and continue')}</Button>}
        </fieldset>
      </form>
      {creationUncertain && <Button variant="soft" disabled={pending} onClick={() => act(async () => {
        if (await sync()) { onCreationChecked(); onClose() }
      })}>{t('Check medicine list')}</Button>}
      {current && <>
        <form className="form-stack" onSubmit={submit(saveStock)}>
          <fieldset className="form-stack" disabled={pending}><legend>{t('Stock')}</legend>
            <div className="form-pair"><TextFields fields={stockFields} values={stock} change={updateStock} numeric={['stock_quantity', 'low_stock_threshold']} /></div>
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
            {file && <small>{t('Photo ready to upload')} · {file.name}</small>}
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
            <div><strong>{row.scheduled_time.slice(0, 5)}</strong><small>{row.dose_quantity} {row.dose_unit} · {row.start_date}{row.end_date ? ' – ' + row.end_date : ''}</small></div>
            <div className="actions"><Button variant="soft" disabled={pending} onClick={() => setSchedule({ id: row.id, fields: scheduleDraft(row, today) })}>{t('Edit')}</Button>
              <Button variant="soft" disabled={pending} onClick={() => setRemove({ id: row.id, photo: false })}>{t('Discontinue')}</Button></div>
          </div>)}
          {schedule ? <form className="form-stack" onSubmit={submit(saveSchedule)}>
            <fieldset className="form-stack" disabled={pending}>
              <div className="form-pair">{scheduleFields.map(([key, title, type, length]) => <label key={key}>{t(title)}
                <input type={type} maxLength={length} inputMode={key === 'dose_quantity' ? 'decimal' : undefined}
                  required={['scheduled_time', 'dose_quantity', 'dose_unit', 'start_date'].includes(key)}
                  min={key === 'end_date' ? schedule.fields.start_date : undefined} value={schedule.fields[key]}
                  onChange={event => setSchedule({ ...schedule, fields: { ...schedule.fields, [key]: event.target.value } })} />
              </label>)}</div>
              <div className="actions"><Button type="submit">{t('Save schedule')}</Button>
                <Button variant="soft" onClick={() => setSchedule(null)}>{t('Cancel')}</Button></div>
            </fieldset>
          </form> : <div><Button variant="soft" disabled={pending} onClick={() => setSchedule({ id: null, fields: scheduleDraft(null, today) })}><Plus size={17} />{t('Add time')}</Button></div>}
        </section>
      </>}
      {pending && <p role="status">{t('Please wait…')}</p>}
      <Notice>{t(error)}</Notice>
      <Notice>{t(refreshError)}</Notice>
      {refreshError && <Button variant="soft" disabled={pending} onClick={() => act(() => sync(current?.id))}>{t('Retry workspace refresh')}</Button>}
    </>}
    {remove && <Confirm title={t(remove.photo ? 'Delete this reference photo?' : 'Discontinue this schedule?')}
      onClose={() => setRemove(null)} onConfirm={removeItem} />}
  </Sheet>
}
