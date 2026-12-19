import React, { useState } from 'react'
import { Bell, Download, Languages, LogOut, Snowflake, Users } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { Button, Confirm, GlassCard, Notice, useAction } from '../components/ui.jsx'
import { ReminderPolicyDetails } from '../components/ColdCard.jsx'
import PatientCredentialForm from '../components/PatientCredentialForm.jsx'
import { policy } from '../domain/medication.js'
import { coldWaveMode } from '../domain/reminders.js'
import { languages } from '../i18n/index.js'
import { notificationPermission, speak } from '../services/browser.js'
import { useApp } from '../state/AppState.jsx'

export default function Settings() {
  const { data, preferences, install, setInstall, run, demo, pushError, setPushEnabled, setSpeechEnabled, locale, t } = useApp()
  const { act, pending, error } = useAction()
  const [confirm, setConfirm] = useState('')
  const [unlinkId, setUnlinkId] = useState(null)
  const [instructions, setInstructions] = useState(false)
  const navigate = useNavigate()
  const role = data.session.role
  const patient = data.patient
  const coldMode = coldWaveMode(preferences)
  const canManageCold = Boolean(patient && (role === 'patient' || patient.linked) &&
    ['normal', 'simulation', 'manual'].includes(coldMode))
  const change = next => run('mutate', 'preferences', next)
  const installed = window.matchMedia('(display-mode: standalone)').matches || navigator.standalone
  return <div className="stack">
    {!demo && role === 'patient' && data.session.needs_credentials && <GlassCard className="stack">
      <h2>{t('Set up login credentials')}</h2>
      <p>{t('Create credentials to log in again after signing out.')}</p>
      <PatientCredentialForm pending={pending} action="Save login credentials" onSubmit={fields => act(async () => {
        if (fields.password !== fields.password_confirmation) throw new Error('Passwords do not match.')
        await run('setupCredentials', fields)
      })} />
    </GlassCard>}
    <GlassCard><h2><Languages size={20} />{t('My language')}</h2>
      <div className="segments language-segments">{Object.entries(languages).map(([key, name]) =>
        <button type="button" key={key} lang={key} disabled={pending} aria-pressed={locale === key} onClick={() => act(() => change({ language: key }))}>{name}</button>)}</div>
    </GlassCard>
    <GlassCard className="stack"><h2><Users size={20} />{t('Caregiver relationship')}</h2>
      <p>{data.patient?.linked ? (role === 'patient' ? data.caregiver?.name : data.patient.name) : t('No caregiver linked')}</p>
      <div className="actions">
        {data.patient?.linked && <Button variant="soft" onClick={() => {
          setUnlinkId(data.patient.linkId); setConfirm('unlink')
        }}>{t('Unlink')}</Button>}
        {role === 'caregiver' && <Button variant="soft" to="/patient-setup">{t('Manage patient')}</Button>}
        {role === 'patient' && !data.patient?.linked && <Button variant="soft" to="/pair">{t('Enter pairing code')}</Button>}
      </div>
    </GlassCard>
    <GlassCard className="stack"><h2><Download size={20} />{t('Install app')}</h2>
      {installed ? <p>Medicine Assistant is installed.</p> :
        <Button variant="soft" disabled={pending} onClick={() => act(async () => {
          if (!install) { setInstructions(!instructions); return }
          await install.prompt()
          setInstall(null)
        })}>{t(install ? 'Install app' : 'Installation help')}</Button>}
      {instructions && <p>Open your browser menu and choose Install app or Add to Home Screen when available. On iPhone, use the Safari Share menu.</p>}
    </GlassCard>
    <GlassCard className="stack"><h2><Bell size={20} />{t('Notification preferences')}</h2>
      <label className="toggle"><input type="checkbox" disabled={pending} checked={preferences.notifications} onChange={event => {
        const checked = event.target.checked
        act(async () => {
          if (!demo) return setPushEnabled(checked)
          if (checked) await notificationPermission()
          await change({ notifications: checked })
        })
      }} />{t('Browser notifications')}</label>
      <label className="toggle"><input type="checkbox" disabled={pending} checked={preferences.speech} onChange={event => {
        const speech = event.target.checked
        if (demo) act(() => change({ speech }))
        else setSpeechEnabled(speech)
      }} />{t('Spoken reminders')}</label>
      {preferences.speech && <Button variant="soft" disabled={pending} onClick={() => act(() => speak(t('Medicine Assistant') + '. ' + t('Spoken reminders'), locale))}>{t('Test spoken playback')}</Button>}
      <small>{t(demo ? 'Reminder playback and notifications depend on browser support and an open app.' : 'Browser notifications require a supported browser.')}</small>
    </GlassCard>
    <GlassCard className="stack cold-card"><h2><Snowflake size={20} />{t('Cold Wave Care')}</h2>
      {demo ? <>
        <label>{t('Activation')}<select value={preferences.mode} disabled={pending} onChange={event => { const mode = event.target.value; act(() => change({ mode })) }}>
          <option value="normal">{t('Normal')}</option><option value="weather">{t('Weather-triggered')}</option>
          <option value="cold">{t('Simulated cold wave')}</option><option value="demo">{t('Simulated cold wave')} · {policy.demo.escalation} min</option>
        </select></label>
        {preferences.mode === 'weather' && <small>Live weather activation will be available with the backend.</small>}
      </> : <>
        <label>{t('Activation')}<select value={coldMode} disabled={pending || !canManageCold} onChange={event => {
          const active = event.target.value === 'simulation'
          act(() => run('setColdWave', patient.id, active))
        }}>
          <option value="normal">{t('Normal')}</option>
          <option value="simulation" disabled={coldMode === 'manual'}>{t('Simulated cold wave')}</option>
          {coldMode === 'weather' && <option value="weather">{t('Weather-triggered')}</option>}
          {coldMode === 'manual' && <option value="manual">{t('Manually activated')}</option>}
          {coldMode === 'active' && <option value="active">{t('Cold Wave Care')}</option>}
        </select></label>
        {patient && <ReminderPolicyDetails />}
      </>}
      {[['stock', 'Early stock warnings'], ['warm', 'Keep-warm message']].map(([key, name]) => <label className="toggle" key={key}>
        <input type="checkbox" disabled={pending || !demo} checked={preferences[key]} onChange={event => { const value = event.target.checked; act(() => change({ [key]: value })) }} />{t(name)}</label>)}
    </GlassCard>
    <div><Button variant="soft" onClick={() => setConfirm('logout')}><LogOut size={17} />{t('Log out')}</Button></div>
    {demo && <GlassCard className="stack demo-panel"><h2>{t('Demo controls')}</h2><p>Load a separate sample workspace with preconfigured medicines, doses and history.</p>
      <div className="actions">{['patient', 'caregiver'].map(item => <Button key={item} variant="soft" disabled={pending} onClick={() => act(async () => { await run('demo', item); navigate('/' + item) })}>Sample {item}</Button>)}</div>
      {data.session.sample && data.patient?.linked && <Button variant="soft" disabled={pending} onClick={() => act(async () => {
        const other = role === 'patient' ? 'caregiver' : 'patient'
        await run('mutate', 'sample-role', { role: other }); navigate('/' + other)
      })}>View this sample as {role === 'patient' ? 'caregiver' : 'patient'}</Button>}
    </GlassCard>}
    <Notice>{t(error || pushError)}</Notice>
    {confirm && <Confirm title={confirm === 'unlink' ? 'Unlink this relationship?' : 'Log out?'} onClose={() => setConfirm('')}
      onConfirm={async () => {
        if (confirm === 'unlink') await run('unlink', unlinkId)
        else { await run('signOut'); navigate('/start', { replace: true }) }
      }}>{confirm === 'unlink' ? 'This ends caregiver access to the linked patient workspace.' : null}</Confirm>}
  </div>
}
