import React, { useEffect, useState } from 'react'
import { ArrowRight, Heart, Users } from 'lucide-react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Button, GlassCard, Notice, useAction } from '../components/ui.jsx'
import PatientCredentialForm from '../components/PatientCredentialForm.jsx'
import { Brand } from '../landing/Landing.jsx'
import { Shell } from '../layouts/Shell.jsx'
import { service } from '../services/api.js'
import { useApp } from '../state/AppState.jsx'

export function RoleChoice() {
  const { demo } = useApp()
  return <Shell plain back="/">
    <div className="auth-brand"><Brand /><h1>How will you use the app?</h1><p>Choose a role to get started.</p></div>
    {[[Heart, 'Patient', 'Check medicines and keep track of doses.'], [Users, 'Caregiver', 'Set up medicines and follow a family member’s schedule.']].map(([Icon, role, detail]) =>
      <Link className="glass role-card" to={'/auth/' + role.toLowerCase()} key={role}><Icon aria-hidden /><span><strong>{role}</strong><small>{detail}</small></span><ArrowRight aria-hidden /></Link>)}
    {demo && <p className="demo-caption">Demo service · Use sample details for accounts and invitations.</p>}
  </Shell>
}

export function Auth({ role }) {
  const [mode, setMode] = useState('login')
  const { run, demo } = useApp()
  const { act, pending, error, setError } = useAction()
  const navigate = useNavigate()
  const title = role === 'patient' ? 'Patient' : 'Caregiver'
  async function submit(event) {
    event.preventDefault()
    const fields = Object.fromEntries(new FormData(event.currentTarget))
    if (mode === 'pair') { navigate('/invite/' + encodeURIComponent(fields.token.trim())); return }
    await act(async () => { await run('authenticate', { role, mode, ...fields }); navigate('/' + role) })
  }
  return <Shell plain title={title} back="/start">
    <GlassCard>
      <div className="segments" aria-label="Account action">
        {[['login', 'Log in'], ['register', 'Create account'], ...(role === 'patient' ? [['pair', 'Pairing code']] : [])].map(([key, text]) =>
          <button type="button" key={key} aria-pressed={mode === key} disabled={pending} onClick={() => { setMode(key); setError('') }}>{text}</button>)}
      </div>
      <form key={mode} className="form-stack" onSubmit={submit}>
        {mode === 'pair' ? <PairingCodeField name="token" /> : <>
          {mode === 'register' && <label>Your name<input name="name" required autoComplete="name" /></label>}
          <label>Email<input name="email" type="email" required maxLength={254} autoComplete="email" /></label>
          {(!demo || role === 'caregiver') && <label>{demo ? 'Demo password' : 'Password'}<input name="password" type="password" required
            minLength={!demo && mode === 'register' ? 12 : undefined} maxLength={128}
            autoComplete={demo ? 'off' : mode === 'register' ? 'new-password' : 'current-password'} />
            {!demo && mode === 'register' && <small>Use at least 12 characters.</small>}</label>}
        </>}
        <Notice>{error}</Notice>
        <Button type="submit" disabled={pending}>{pending ? 'Please wait…' : { login: 'Log in', register: 'Create account', pair: 'Find invitation' }[mode]} <ArrowRight size={17} /></Button>
      </form>
      {mode === 'pair' && <p className="form-note">You can also open the invitation link from your caregiver.</p>}
      {demo && <p className="form-note">Demo accounts last for this tab session. Use sample details. The demo does not verify passwords.</p>}
    </GlassCard>
    {demo && <Button variant="soft" disabled={pending} onClick={() => act(async () => { await run('demo', role); navigate('/' + role) })}>Open sample dashboard</Button>}
  </Shell>
}

export function PairingCodeField({ name }) {
  const { demo } = useApp()
  return <label>Temporary pairing code<input name={name} required autoComplete="off"
    inputMode={demo ? undefined : 'numeric'} pattern={demo ? undefined : '[0-9]{6}'}
    maxLength={demo ? 8 : 6} autoCapitalize={demo ? 'characters' : 'none'}
    placeholder={demo ? 'Enter the code' : 'Enter the six-digit code'} /></label>
}

const invitationMessages = {
  invalid: 'This invitation is invalid or has been revoked.',
  expired: 'This invitation has expired. Ask your caregiver for a new one.',
  used: 'This invitation has already been used.',
}

export function Invitation() {
  const { token } = useParams()
  const { run, demo, data, error: workspaceError, load, t } = useApp()
  const navigate = useNavigate()
  const [lookup, setLookup] = useState(null)
  const [attempt, setAttempt] = useState(0)
  const { act, pending, error } = useAction()
  const invite = lookup?.token === token && lookup.attempt === attempt ? lookup.result : null
  const signedIn = Boolean(data?.session)
  useEffect(() => {
    let active = true
    const save = result => { if (active) setLookup({ token, attempt, result }) }
    service.invitation(token).then(save).catch(failure => save({ status: 'error', message: failure.message }))
    return () => { active = false }
  }, [token, attempt])
  async function join(fields) {
    try {
      if (fields.password !== fields.password_confirmation) throw new Error('Passwords do not match.')
      await run('accept', token, fields)
      navigate('/patient', { replace: true })
    } catch (failure) {
      if (Object.hasOwn(invitationMessages, failure.invitationStatus)) {
        setLookup({ token, attempt, result: { status: failure.invitationStatus } })
        return
      }
      if (demo) setAttempt(attempt + 1)
      throw failure
    }
  }
  return <Shell plain title="Caregiver invitation" back="/auth/patient">
    {!invite ? <GlassCard><p role="status">Checking invitation…</p></GlassCard> : invite.status !== 'valid' ?
      <GlassCard className="notice stack"><h2>{t(invitationMessages[invite.status] || invite.message || 'The invitation could not be loaded.')}</h2>
        {invite.status === 'error' && <Button variant="soft" onClick={() => setAttempt(attempt + 1)}>Retry</Button>}</GlassCard> :
      <GlassCard className="stack"><h2>Join {invite.caregiver}</h2>
        <p>Your caregiver will be able to manage your medicine schedule and view your dose history and alerts. You can unlink in Settings.</p>
        {demo && <p className="form-note">Demo invitation · This pairing is simulated within this tab.</p>}
        {!demo && !data && (workspaceError ?
          <><Notice>{workspaceError}</Notice><Button variant="soft" onClick={load}>Retry session check</Button></> :
          <p role="status">Checking your session…</p>)}
        {signedIn && <p>Sign out to join with a new patient account. Your existing profile will stay with your current account.</p>}
        <Notice>{t(error)}</Notice>
        {signedIn ?
          <Button variant="soft" disabled={pending} onClick={() => act(() => run('signOut'))}>{pending ? 'Signing out…' : 'Sign out to continue'}</Button> :
          data && <>
            <p>{t('Create credentials to log in again after signing out.')}</p>
            <PatientCredentialForm key={token} pending={pending} onSubmit={fields => act(() => join(fields))} action="Accept and join" />
          </>}
      </GlassCard>}
  </Shell>
}
