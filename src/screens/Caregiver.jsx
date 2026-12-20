import React, { useEffect, useState } from 'react'
import { BellRing, Copy, Share2, UserRound } from 'lucide-react'
import { Button, DoseRow, GlassCard, Notice, useAction } from '../components/ui.jsx'
import { ColdCard } from '../components/ColdCard.jsx'
import CaregiverAlerts from '../components/CaregiverAlerts.jsx'
import { stockDays } from '../domain/medication.js'
import { formatDisplayTime, pluralUnit } from '../domain/medicineCatalog.js'
import { languages } from '../i18n/index.js'
import { service } from '../services/api.js'
import { useApp } from '../state/AppState.jsx'
import { Greeting } from './Home.jsx'

function pendingInvitation(invitations, now) {
  return invitations.findLast(item => !item.used && (!item.status || item.status === 'valid') && item.expires > now.getTime())
}

function PatientPicker({ disabled = false, onSelect }) {
  const { data, run } = useApp()
  const { id: selectedId, status } = data.patient ?? {}
  const { id: accountId } = data.session
  const [list, setList] = useState(null)
  const [failure, setFailure] = useState('')
  const [attempt, setAttempt] = useState(0)
  const { act, error, pending } = useAction()
  useEffect(() => {
    let active = true
    setFailure('')
    service.listPatients().then(result => {
      if (active) setList({ accountId, patients: result.patients })
    }).catch(problem => {
      if (active) setFailure(problem.message)
    })
    return () => { active = false }
  }, [accountId, selectedId, status, data.updated, attempt])
  const patients = list?.accountId === accountId ? list?.patients : null
  if (failure) return <div><Notice>{failure}</Notice><Button variant="soft" onClick={() => setAttempt(attempt + 1)}>Retry patient list</Button></div>
  if (!patients) return <small role="status">Loading patients…</small>
  if (patients.length < 2) return null
  return <div>
    <label>Selected patient<select value={selectedId ?? ''} disabled={disabled || pending} onChange={event => {
      const id = event.target.value
      act(async () => { await run('load', id); onSelect?.() })
    }}>
      {!patients.some(patient => patient.id === selectedId) && <option value="" disabled>Choose a patient</option>}
      {patients.map(patient => <option key={patient.id} value={patient.id}>{patient.name}{patient.city ? ' · ' + patient.city : ''}</option>)}
    </select></label>
    <Notice>{error}</Notice>
  </div>
}

function InviteCard({ invite, secret, patientId }) {
  const { demo, run } = useApp()
  const { act, error, pending } = useAction()
  const [copied, setCopied] = useState(false)
  const url = secret && new URL('#/invite/' + encodeURIComponent(secret.token), window.location.href).href
  return <GlassCard className="stack">
    <h2>Waiting for acceptance</h2>
    <small>Expires {new Date(invite.expires).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}.</small>
    {secret ? <>
      <p>Pairing code <strong className="pairing-code">{secret.code}</strong></p>
      <label>Invitation link<input readOnly value={url} onFocus={event => event.target.select()} /></label>
      <div className="actions">
        {navigator.clipboard && <Button variant="soft" disabled={pending} onClick={() => act(async () => {
          await navigator.clipboard.writeText(url); setCopied(true)
        })}><Copy size={17} />{copied ? 'Copied' : 'Copy link'}</Button>}
        {navigator.share && <Button variant="soft" disabled={pending} onClick={() => act(async () => {
          try { await navigator.share({ title: 'Medicine Assistant invitation', url }) }
          catch (failure) { if (failure.name !== 'AbortError') throw failure }
        })}><Share2 size={17} />Share</Button>}
      </div>
    </> : <p>The link and code are shown when you create the invitation. Replace it to generate a new link and code.</p>}
    {demo && <p className="form-note">Demo invitations work within this tab session. Open the link here to try acceptance.</p>}
    <div className="actions">
      <Button variant="soft" disabled={pending} onClick={() => act(() => run('createInvitation', patientId))}>{pending ? 'Please wait…' : 'Replace invitation'}</Button>
      {!demo && <Button variant="soft" disabled={pending} onClick={() => act(() => run('revokeInvitation', invite.id))}>Revoke invitation</Button>}
    </div>
    <Notice>{error}</Notice>
  </GlassCard>
}

export function PatientSetup() {
  const { data, run, now, demo, invitationSecret } = useApp()
  const { act, error, pending } = useAction()
  const [creating, setCreating] = useState(false)
  const patient = creating ? null : data.patient
  const invite = pendingInvitation(data.invitations, now)
  const recentSecret = invite?.id && invitationSecret?.id === invite.id ? invitationSecret : null
  const canInvite = patient && !patient.linked && (demo || patient.status === 'pending')
  const activeMedicines = data.medicines.filter(medicine => !medicine.archived)
  return <div className="stack">
    <GlassCard className="stack">
      {!demo && <>
        <PatientPicker disabled={pending} onSelect={() => setCreating(false)} />
        {data.patient && <div><Button variant="soft" disabled={pending} onClick={() => setCreating(!creating)}>
          {creating ? 'Cancel new profile' : 'Add another patient'}</Button></div>}
      </>}
      <form key={creating ? 'new' : patient?.id ?? 'profile'} className="form-stack" onSubmit={event => {
        event.preventDefault()
        const fields = Object.fromEntries(new FormData(event.currentTarget))
        act(async () => { await run('savePatient', fields, patient?.id); setCreating(false) })
      }}>
        <label>Patient name<input name="name" defaultValue={patient?.name ?? ''} maxLength={200} required /></label>
        <label>Preferred language<select name="language" defaultValue={patient?.language ?? 'en'}>{Object.entries(languages).map(([key, name]) => <option key={key} value={key}>{name}</option>)}</select></label>
        <label>City<input name="city" defaultValue={patient?.city ?? ''} maxLength={200} required /></label>
        <Button type="submit" disabled={pending}>{pending ? 'Saving…' : patient ? 'Save patient profile' : 'Create patient profile'}</Button>
      </form>
    </GlassCard>
    {patient && <GlassCard className="stack"><h2>Medicines and schedule</h2>
      <p>{activeMedicines.length ? activeMedicines.map(medicine => medicine.name).join(', ') : 'No medicines have been added yet.'}</p>
      <Button to="/medicines" variant="soft">Manage medicines</Button>
    </GlassCard>}
    {canInvite && (invite ?
      <InviteCard key={invite.id ?? invite.token} invite={invite} secret={demo ? invite : recentSecret} patientId={patient.id} /> :
      <GlassCard className="stack"><h2>Invite your patient</h2><p>Generate an invitation link and a pairing code valid for 24 hours.</p>
        <Button disabled={pending} onClick={() => act(() => run('createInvitation', patient.id))}>{pending ? 'Generating…' : 'Generate invitation'}</Button></GlassCard>)}
    <Notice>{error}</Notice>
  </div>
}

export default function Caregiver() {
  const { data, doses, mode, now, preferences, thresholds, t, demo } = useApp()
  const patient = data.patient
  const invite = pendingInvitation(data.invitations, now)
  const state = !patient ? 'No patient yet' : patient.linked ? 'Active' : invite ? 'Invitation pending' : patient.unlinked ? 'Unlinked' : 'Ready to invite'
  const actionableDoses = doses.filter(dose => dose.status !== 'cancelled')
  const counts = {
    taken: actionableDoses.filter(d => d.status === 'taken').length,
    due: actionableDoses.filter(d => d.status === 'due').length,
    upcoming: actionableDoses.filter(d => d.status === 'upcoming').length,
    skipped: actionableDoses.filter(d => d.status === 'skipped').length,
    unconfirmed: actionableDoses.filter(d => d.status === 'unconfirmed').length,
  }
  const low = (demo && patient && (mode === 'normal' || preferences.stock) ? data.medicines : []).filter(medicine => !medicine.archived && stockDays(medicine) !== null && stockDays(medicine) <= thresholds.stockDays)
  const apiLow = !demo ? (data.alerts ?? []).filter(row => row.kind === 'low_stock') : []

  return <div className="stack">
    <Greeting name={data.session.name} />
    <GlassCard className="stack patient-compact">
      <div className="media-row responsive-summary">
        <span className="photo-tile"><UserRound /></span>
        <div>
          <h2>{patient?.name ?? t(state)}</h2>
          <small>{[patient?.city, patient && t(state)].filter(Boolean).join(' · ') || t('Set up a profile to share a medication schedule.')}</small>
        </div>
        <Button variant="soft" to="/patient-setup">{patient ? t('Manage patient') : t('Set up patient')}</Button>
      </div>
      {!demo && <PatientPicker />}
    </GlassCard>

    {patient && <GlassCard className="stack">
      <div className="spread">
        <h2>{t("Today's progress")}</h2>
        <strong>{counts.taken} {t('of')} {actionableDoses.length} {t('doses taken')}</strong>
      </div>
      <progress max={Math.max(1, actionableDoses.length)} value={counts.taken} aria-label={t("Today's progress")} />
      <div className="progress-meta">
        {[['taken', 'Taken'], ['due', 'Due'], ['upcoming', 'Upcoming'], ['skipped', 'Skipped'], ['unconfirmed', 'Unconfirmed']].map(([key, label]) =>
          <span key={key} className={'status status-' + key}>{counts[key]} {t(label)}</span>)}
      </div>
    </GlassCard>}

    {demo ? <GlassCard className="stack"><h2><BellRing size={20} />{t('Important family alerts')}</h2>
      <small>Demo alerts · Visible in this workspace</small>
      {!data.alerts.length && !low.length && <p>{t("You're all caught up.")}</p>}
      {data.alerts.slice(0, 5).map(alert => <p className="alert-row" key={alert.key}>
        {alert.medicine} · {alert.type === 'scan-help' ? 'Help requested' : 'Dose unconfirmed'} · {alert.time}
      </p>)}
    </GlassCard> : <CaregiverAlerts key={`${data.session.id}:${patient?.id}:${patient?.linked}`} patient={patient} />}

    {patient && <GlassCard className="stack">
      <h2>{t("Today's medication schedule")}</h2>
      {actionableDoses.length ? actionableDoses.map(dose => <DoseRow key={dose.id} dose={{ ...dose, time: formatDisplayTime(dose.time) }} />) : <p>{t('No doses scheduled')}</p>}
    </GlassCard>}

    <ColdCard alwaysShow />

    {(low.length > 0 || apiLow.length > 0) && <GlassCard className="stack">
      <h2>{t('Low-stock warnings')}</h2>
      {low.map(medicine => <p className="notice" key={medicine.id}>{medicine.name} · {stockDays(medicine)} {pluralUnit(stockDays(medicine), t('day'), t('days'))} {t('remaining')}</p>)}
      {apiLow.map(alert => <p className="notice" key={alert.medicine_id}>{[alert.brand_name, `${alert.estimated_days_remaining} ${t('days remaining')}`].filter(Boolean).join(' · ')}</p>)}
    </GlassCard>}
  </div>
}
