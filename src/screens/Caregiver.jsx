import React, { useState } from 'react'
import { BellRing, Copy, Share2, UserRound } from 'lucide-react'
import { Button, DoseRow, GlassCard, Notice, useAction } from '../components/ui.jsx'
import { ColdCard } from '../components/ColdCard.jsx'
import { stockDays } from '../domain/medication.js'
import { languages } from '../i18n/index.js'
import { useApp } from '../state/AppState.jsx'
import { Greeting } from './Home.jsx'

function InviteCard({ invite }) {
  const { demo, run } = useApp()
  const { act, error, pending } = useAction()
  const [copied, setCopied] = useState(false)
  const url = new URL('#/invite/' + invite.token, window.location.href).href
  return <GlassCard className="stack">
    <h2>Waiting for acceptance</h2>
    <p>Pairing code <strong className="pairing-code">{invite.code}</strong></p>
    <small>Expires at {new Date(invite.expires).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}.</small>
    <label>Invitation link<input readOnly value={url} onFocus={event => event.target.select()} /></label>
    <div className="actions"><Button variant="soft" disabled={pending} onClick={() => act(async () => {
      await navigator.clipboard.writeText(url); setCopied(true)
    })}><Copy size={17} />{copied ? 'Copied' : 'Copy link'}</Button>
    {navigator.share && <Button variant="soft" disabled={pending} onClick={() => act(async () => {
      try { await navigator.share({ title: 'Medicine Assistant invitation', url }) }
      catch (failure) { if (failure.name !== 'AbortError') throw failure }
    })}><Share2 size={17} />Share</Button>}</div>
    {demo && <p className="form-note">Demo invitations work within this tab session. Open the link here to try acceptance.</p>}
    <Button variant="soft" disabled={pending} onClick={() => act(() => run('mutate', 'invite', {}))}>Replace invitation</Button>
    <Notice>{error}</Notice>
  </GlassCard>
}

export function PatientSetup() {
  const { data, run, now } = useApp()
  const { act, error, pending } = useAction()
  const patient = data.patient
  const invite = [...data.invitations].reverse().find(item => !item.used && item.expires > now.getTime())
  const activeMedicines = data.medicines.filter(medicine => !medicine.archived)
  return <div className="stack">
    <GlassCard>
      <form className="form-stack" onSubmit={event => {
        event.preventDefault()
        const fields = Object.fromEntries(new FormData(event.currentTarget))
        act(() => run('mutate', 'patient', fields))
      }}>
        <label>Patient name<input name="name" defaultValue={patient?.name ?? ''} required /></label>
        <label>Preferred language<select name="language" defaultValue={patient?.language ?? 'en'}>{Object.entries(languages).map(([key, name]) => <option key={key} value={key}>{name}</option>)}</select></label>
        <label>City<input name="city" defaultValue={patient?.city ?? ''} required /></label>
        <Button type="submit" disabled={pending}>{patient ? 'Save patient profile' : 'Create patient profile'}</Button>
      </form>
    </GlassCard>
    {patient && <GlassCard className="stack"><h2>Medicines and schedule</h2>
      <p>{activeMedicines.length ? activeMedicines.map(medicine => medicine.name).join(', ') : 'Add a medicine, reference photograph and schedule before inviting your patient.'}</p>
      <Button to="/medicines" variant="soft">Manage medicines</Button>
    </GlassCard>}
    {patient && !patient.linked && (invite ? <InviteCard key={invite.token} invite={invite} /> :
      <GlassCard className="stack"><h2>Invite your patient</h2><p>Generate an invitation link and a pairing code valid for 30 minutes.</p>
        <Button disabled={pending || !activeMedicines.length} onClick={() => act(() => run('mutate', 'invite', {}))}>Generate invitation</Button></GlassCard>)}
    <Notice>{error}</Notice>
  </div>
}

export default function Caregiver() {
  const { data, doses, mode, now, preferences, thresholds, t, demo } = useApp()
  const patient = data.patient
  const invite = data.invitations.find(item => !item.used && item.expires > now.getTime())
  const state = !patient ? 'No patient yet' : patient.linked ? 'Active' : invite ? 'Invitation pending' : patient.unlinked ? 'Unlinked' : 'Ready to invite'
  const low = (patient && (mode === 'normal' || preferences.stock) ? data.medicines : []).filter(medicine => !medicine.archived && stockDays(medicine) !== null && stockDays(medicine) <= thresholds.stockDays)
  return <div className="stack"><Greeting name={data.session.name} />
    <GlassCard className="stack"><div className="media-row"><span className="photo-tile"><UserRound /></span><div><h2>{patient?.name ?? state}</h2><p>{[patient?.city, patient && state].filter(Boolean).join(' · ') || 'Set up a profile to share a medication schedule.'}</p></div></div>
      <Button variant="soft" to="/patient-setup">{patient ? t('Manage patient') : 'Set up patient'}</Button>
    </GlassCard>
    {patient && <GlassCard><h2>{t('Today’s doses')}</h2>{doses.length ? doses.map(dose => <DoseRow key={dose.id} dose={dose} />) : <p>{t('No doses scheduled')}</p>}</GlassCard>}
    <ColdCard />
    <GlassCard><h2><BellRing size={20} />{t('Recent alerts')}</h2>
      {demo && <small>Demo alerts · Visible in this workspace</small>}
      {!data.alerts.length && !low.length && <p>{t('No recent alerts.')}</p>}
      {low.map(medicine => <p className="notice" key={medicine.id}>{medicine.name} · Low stock · {stockDays(medicine)} days remaining</p>)}
      {data.alerts.slice(0, 5).map(alert => <p className="alert-row" key={alert.key}>{alert.medicine} · {alert.type === 'scan-help' ? 'Help requested' : 'Dose unconfirmed'} · {alert.time}</p>)}
    </GlassCard>
    {data.updated && <p className="form-note">Last updated {new Date(data.updated).toLocaleString()}</p>}
  </div>
}
