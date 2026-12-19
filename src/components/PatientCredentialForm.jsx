import React from 'react'
import { useApp } from '../state/AppState.jsx'
import { Button } from './ui.jsx'

export default function PatientCredentialForm({ pending, onSubmit, action }) {
  const { t } = useApp()
  return <form className="form-stack" onSubmit={event => {
    event.preventDefault()
    onSubmit(Object.fromEntries(new FormData(event.currentTarget)))
  }}>
    <fieldset className="form-stack" disabled={pending}>
      <label>{t('Email')}<input name="email" type="email" required maxLength={254} autoComplete="username" /></label>
      <label>{t('Password')}<input name="password" type="password" required minLength={12} maxLength={128} autoComplete="new-password" />
        <small>{t('Use a password of at least 12 characters.')}</small></label>
      <label>{t('Confirm password')}<input name="password_confirmation" type="password" required minLength={12} maxLength={128} autoComplete="new-password" /></label>
      <Button type="submit">{t(pending ? 'Please wait…' : action)}</Button>
    </fieldset>
  </form>
}
