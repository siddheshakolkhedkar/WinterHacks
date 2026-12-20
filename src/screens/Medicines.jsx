import React, { useState } from 'react'
import { Camera, MoreHorizontal, Pencil, Plus, X } from 'lucide-react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Button, Confirm, GlassCard, Notice, PhotoTile, Sheet, useAction } from '../components/ui.jsx'
import { label, stockDays } from '../domain/medication.js'
import { formatDisplayTime, pluralUnit } from '../domain/medicineCatalog.js'
import { service } from '../services/api.js'
import { photoData } from '../services/browser.js'
import { useApp } from '../state/AppState.jsx'
import ReferencePhoto from '../components/ReferencePhoto.jsx'
import MedicineEditor from './MedicineEditor.jsx'

const blankIngredient = () => ({ name: '', strength: '', unit: '' })
const blankMedicine = () => ({ name: '', ingredients: [blankIngredient()], form: '', release: '', times: [], quantity: '1', stock: null, photo: '' })

function MedicineForm({ medicine, onClose }) {
  const { run, demo, t } = useApp()
  const { act, pending, error } = useAction()
  const [draft, setDraft] = useState(() => medicine ?? blankMedicine())
  const [review, setReview] = useState(false)
  const [reviewed, setReviewed] = useState(false)
  const change = (key, value) => {
    setDraft(current => ({ ...current, [key]: value }))
    if (['name', 'ingredients', 'form', 'release'].includes(key)) setReviewed(false)
  }
  const setAt = (field, index, value) => change(field, draft[field].map((item, i) => index === i ? value : item))
  const removeAt = (field, index) => change(field, draft[field].filter((_, i) => index !== i))
  async function extract() {
    const fields = await service.extract({ image: draft.photo })
    setDraft(current => ({ ...current, name: fields.name ?? '', ingredients: fields.ingredients?.length ? fields.ingredients : [blankIngredient()], form: fields.form ?? '', release: fields.release ?? '' }))
    setReview(true)
    setReviewed(false)
  }
  return <Sheet title={medicine ? 'Edit medicine' : 'Register medicine'} onClose={() => { if (!pending) onClose() }}>
    <form className="form-stack" onSubmit={event => {
      event.preventDefault()
      act(async () => {
        if (review && !reviewed) throw new Error('Review the extracted label fields before saving.')
        if (new Set(draft.times).size !== draft.times.length) throw new Error('Enter different times for each scheduled dose.')
        const ingredients = draft.ingredients.map(item => ({ ...item, name: item.name.trim(), unit: item.unit.trim(), strength: String(item.strength ?? '').trim() }))
          .filter(item => item.name || item.unit || item.strength)
        const identity = { name: draft.name.trim(), form: draft.form.trim(), release: draft.release.trim() }
        if (!identity.name || !ingredients.some(item => item.strength)) throw new Error('Enter a medicine name and strength.')
        if (review && (!identity.form || !identity.release || ingredients.some(item => !item.name || !item.unit || !item.strength))) throw new Error('Complete every medicine identity field.')
        await run('mutate', 'medicine', { ...draft, ...identity, ingredients, times: [...draft.times].sort(),
          stock: draft.stock === '' ? null : draft.stock, identity_status: review ? 'confirmed' : 'unconfirmed' })
        onClose()
      })
    }}>
      <div className="media-row"><PhotoTile medicine={draft} /><label>Reference photograph<input type="file" accept="image/*" disabled={pending} onChange={event => {
        const file = event.target.files[0]
        if (file) act(async () => change('photo', await photoData(file)))
      }} /></label></div>
      <div className="actions">
        <Button variant="soft" disabled={!draft.photo || pending} onClick={() => act(extract)}><Camera size={18} />{demo ? 'Simulate photo extraction' : 'Extract from photo'}</Button>
        {draft.photo && <Button variant="soft" disabled={pending} onClick={() => change('photo', '')}>Remove photo</Button>}
      </div>
      {review && <Notice>{demo ? 'Sample extraction uses fictional fields. Review and replace them with the label details.' : 'Review the extracted fields against the original label.'}</Notice>}
      <label>Medicine name<input required value={draft.name} onChange={event => change('name', event.target.value)} /></label>
      <fieldset><legend>Active ingredients</legend>{draft.ingredients.map((ingredient, index) => <div className="ingredient-grid" key={index}>
        {[['name', 'Ingredient'], ['strength', 'Strength'], ['unit', 'Unit']].map(([key, title]) =>
          <label key={key}>{title}<input required={review} value={ingredient[key]} onChange={event => setAt('ingredients', index, { ...ingredient, [key]: event.target.value })} /></label>)}
        {draft.ingredients.length > 1 && <Button className="icon-button" variant="soft" aria-label={'Remove ingredient ' + (index + 1)} onClick={() => removeAt('ingredients', index)}><X size={17} /></Button>}
      </div>)}
      <Button variant="soft" onClick={() => change('ingredients', [...draft.ingredients, blankIngredient()])}><Plus size={17} />Add ingredient</Button></fieldset>
      <div className="form-pair"><label>Formulation<input required={review} placeholder="e.g. Tablet" value={draft.form} onChange={event => change('form', event.target.value)} /></label>
        <label>Release<input required={review} placeholder="e.g. Immediate release" value={draft.release} onChange={event => change('release', event.target.value)} /></label></div>
      <fieldset><legend>Daily schedule</legend>{draft.times.map((time, index) => <div className="schedule-input" key={index}>
        <label>Time {index + 1}<input required type="time" value={time} onChange={event => setAt('times', index, event.target.value)} /></label>
        <Button className="icon-button" variant="soft" aria-label={'Remove time ' + (index + 1)} onClick={() => removeAt('times', index)}><X size={17} /></Button>
      </div>)}<Button variant="soft" onClick={() => change('times', [...draft.times, ''])}><Plus size={17} />Add time</Button></fieldset>
      <div className="form-pair"><label>Units per dose<input required={draft.times.length > 0} type="number" min="0.01" step="any" value={draft.quantity} onChange={event => change('quantity', event.target.value)} /></label>
        <label>Stock units (optional)<input type="number" min="0" step="any" value={draft.stock ?? ''} onChange={event => change('stock', event.target.value)} /></label></div>
      {review && <label className="toggle"><input type="checkbox" required checked={reviewed} onChange={event => setReviewed(event.target.checked)} />I verified the medicine identity fields against the label.</label>}
      <Notice>{t(error)}</Notice>
      <Button disabled={pending} type="submit">{pending ? 'Please wait…' : 'Save medicine'}</Button>
    </form>
  </Sheet>
}

function MedicineRow({ medicine, onEdit, onArchive }) {
  const { demo, t } = useApp()
  const [menuOpen, setMenuOpen] = useState(false)
  const days = demo ? stockDays(medicine) : null
  const scale = Math.max(7, days ?? 0)
  const images = medicine.images ?? []
  const reference = images.find(image => image.is_primary && image.url) ?? images.find(image => image.url) ?? images[0]
  const rawTimes = demo ? medicine.times : [...new Set((medicine.daily_schedules ?? [])
    .filter(row => row.is_active).map(row => row.scheduled_time.slice(0, 5)))]
  const formattedTimes = rawTimes.map(formatDisplayTime)
  const incompleteLegacy = !demo && medicine.identity_status === 'unconfirmed'
  const isLowStock = !demo && medicine.stock_quantity != null && medicine.low_stock_threshold != null
    && Number(medicine.stock_quantity) <= Number(medicine.low_stock_threshold)

  return <GlassCard className="medicine-row stack">
    <div className="media-row">
      {demo ? <PhotoTile medicine={medicine} /> : <ReferencePhoto medicine={medicine} reference={reference} />}
      <div>
        <h2>{medicine.name}</h2>
        <small>{[demo ? label(medicine) : (medicine.display_strength || medicine.generic_label), medicine.formulation].filter(Boolean).join(' · ')}</small>
        <p>{formattedTimes.length ? formattedTimes.join(' · ') : t('No reminder time added')}</p>
      </div>
      {onEdit && <div className="actions">
        <Button className="icon-button" variant="soft" aria-label={t('Edit') + ' ' + medicine.name} onClick={onEdit}><Pencil size={18} /></Button>
        {onArchive && <div className="more-actions-wrap">
          <Button className="icon-button" variant="soft" aria-label={t('More actions') + ' ' + medicine.name} aria-expanded={menuOpen}
            onClick={() => setMenuOpen(open => !open)}><MoreHorizontal size={18} /></Button>
        </div>}
      </div>}
    </div>
    {menuOpen && onArchive && <div className="menu-popover">
      <Button variant="soft" onClick={() => { setMenuOpen(false); onArchive() }}>{t('Discontinue')}</Button>
    </div>}
    {incompleteLegacy && <p className="notice">{t('Review medicine details')}</p>}
    {!formattedTimes.length && onEdit && <div><Button variant="soft" onClick={onEdit}>{t('Add schedule')}</Button></div>}
    {days !== null && <div><progress max={scale} value={days} aria-label={medicine.name + ' estimated days of stock'} />
      <small>{medicine.stock} {pluralUnit(medicine.stock, t('unit'))} · {days} {pluralUnit(days, t('day'), t('days'))} {t('remaining')}</small></div>}
    {!demo && (medicine.stock_quantity != null && medicine.stock_unit ? <div className="spread">
      <div>
        <small>{medicine.stock_quantity} {pluralUnit(medicine.stock_quantity, medicine.stock_unit)} {t('remaining')}</small>
        {medicine.low_stock_threshold != null && <small>{t('Refill alert at')} {medicine.low_stock_threshold} {pluralUnit(medicine.low_stock_threshold, medicine.stock_unit)}</small>}
      </div>
      {isLowStock && <span className="status status-unconfirmed">{t('Low stock')}</span>}
    </div> : <small>{t('Stock not tracked')}</small>)}
  </GlassCard>
}

export default function Medicines() {
  const { data, run, demo, t } = useApp()
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const [edit, setEdit] = useState(null)
  const [archive, setArchive] = useState(null)
  const [refreshError, setRefreshError] = useState('')
  const [checkPatient, setCheckPatient] = useState(null)
  const { act, pending } = useAction()
  if (!data.patient) return <GlassCard className="stack"><h2>{t('No patient yet')}</h2><p>{t('Create a patient profile before adding medicines.')}</p><Button to="/patient-setup">{t('Set up patient')}</Button></GlassCard>
  const patientId = data.patient.id
  const patient = data.session.role === 'patient'
  const editor = edit ?? (patient && params.get('add') === '1' ? { medicine: null, patientId } : null)
  const patientRegistration = patient && editor && !editor.medicine
  const checkNeeded = !demo && checkPatient === patientId
  const closeEditor = () => {
    setEdit(null)
    if (patientRegistration) navigate(checkNeeded ? '/medicines' : '/patient', { replace: true })
  }
  const active = data.medicines.filter(item => !item.archived)
  const archived = data.medicines.filter(item => item.archived)
  async function refresh() {
    try {
      const workspace = await run('refresh')
      if (workspace?.patient?.id === checkPatient) setCheckPatient(null)
      setRefreshError('')
    } catch {
      setRefreshError('The workspace could not refresh. Retry the refresh to check the saved data.')
    }
  }
  function open(medicine) { setEdit({ medicine, patientId }) }
  return <div className="stack">
    <div className="spread">
      <div><small>{data.patient.name}</small></div>
      <Button disabled={checkNeeded} onClick={() => open(null)}><Plus size={18} aria-hidden />{t('Add medicine')}</Button>
    </div>
    {refreshError && <div><Notice>{t(refreshError)}</Notice><Button variant="soft" disabled={pending} onClick={() => act(refresh)}>{t('Retry workspace refresh')}</Button></div>}
    {checkNeeded && !editor && <GlassCard className="stack">
      <Notice>{t('Registration may have saved. Check the medicine list before starting another registration.')}</Notice>
      <div><Button variant="soft" disabled={pending} onClick={() => act(refresh)}>{t('Check medicine list')}</Button></div>
    </GlassCard>}
    {!active.length && <GlassCard className="stack">
      <h2>{t('No medicines added yet')}</h2>
      <p>{t('Add your first medicine')}</p>
      <div><Button disabled={checkNeeded} onClick={() => open(null)}><Plus size={18} aria-hidden />{t('Add medicine')}</Button></div>
    </GlassCard>}
    {active.map(medicine => <MedicineRow key={medicine.id} medicine={medicine} onEdit={() => open(medicine)} onArchive={() => setArchive({ medicine, patientId })} />)}
    {archived.length > 0 && <section className="stack"><h2>{t('Archived medicines')}</h2>{archived.map(medicine => <MedicineRow key={medicine.id} medicine={medicine} />)}</section>}
    {editor && editor.patientId === patientId && (demo
      ? <MedicineForm medicine={editor.medicine} onClose={closeEditor} />
      : <MedicineEditor medicine={editor.medicine} onClose={closeEditor} onRegistered={patientRegistration ? closeEditor : undefined}
        onUncertainCreate={() => setCheckPatient(patientId)} onCreationChecked={() => setCheckPatient(null)} />)}
    {archive && archive.patientId === patientId && <Confirm title={t('Discontinue') + ' ' + archive.medicine.name + '?'} onClose={() => setArchive(null)} onConfirm={async () => {
      if (demo) await run('mutate', 'archive', { id: archive.medicine.id })
      else {
        await service.archiveMedicine(archive.medicine.id)
        await refresh()
      }
    }}>
      {t('Previous dose records will stay in the calendar, and future reminders will stop.')}
    </Confirm>}
  </div>
}
