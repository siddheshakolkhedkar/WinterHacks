import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { dateKey, getDoses, policy } from '../domain/medication.js'
import { translate } from '../i18n/index.js'
import { demo, service } from '../services/api.js'
import { speak } from '../services/browser.js'

const Context = createContext()

export function AppProvider({ children }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [now, setNow] = useState(() => new Date())
  const [install, setInstall] = useState(null)
  const queue = useRef(Promise.resolve())
  const shown = useRef(new Set())
  const run = useCallback((method, ...args) => {
    const result = queue.current.then(async () => {
      const next = await service[method](...args)
      setData(next)
      setError('')
      return next
    })
    queue.current = result.catch(() => {})
    return result
  }, [])
  const load = useCallback(() => run('load').catch(failure => setError(failure.message)), [run])
  useEffect(() => { load() }, [load])
  useEffect(() => {
    const refresh = () => setNow(new Date())
    const timer = setInterval(refresh, 15000)
    window.addEventListener('focus', refresh)
    const handleInstall = event => { event.preventDefault(); setInstall(event) }
    const handleInstalled = () => setInstall(null)
    window.addEventListener('beforeinstallprompt', handleInstall)
    window.addEventListener('appinstalled', handleInstalled)
    return () => {
      clearInterval(timer)
      window.removeEventListener('focus', refresh)
      window.removeEventListener('beforeinstallprompt', handleInstall)
      window.removeEventListener('appinstalled', handleInstalled)
    }
  }, [])
  const preferences = data?.preferences ?? {}
  const locale = preferences.language ?? 'en'
  const t = useCallback(key => translate(locale, key), [locale])
  const mode = preferences.mode === 'weather' ? (data?.weatherCold ? 'cold' : 'normal') : preferences.mode ?? 'normal'
  const thresholds = data?.policy?.[mode] ?? policy[mode] ?? policy.normal
  const dosesFor = day => getDoses(data?.medicines ?? [], data?.records ?? {}, day, now)
  const today = dateKey(now)
  const doses = dosesFor(today).map(dose => {
    if (dose.status === 'due' && now.getTime() >= dose.starts + thresholds.escalation * 60000) return { ...dose, status: 'unconfirmed' }
    return dose
  })
  useEffect(() => { document.documentElement.lang = locale }, [locale])
  useEffect(() => {
    if (!data?.session) { shown.current.clear(); return }
    for (const dose of doses) {
      const outstanding = ['due', 'unconfirmed'].includes(dose.status) && !(dose.snoozedUntil > now.getTime())
      if (!outstanding) continue
      if (demo && data.patient?.linked && dose.status === 'unconfirmed' && !data.alerts.some(alert => alert.key === dose.id) && !shown.current.has(dose.id)) {
        shown.current.add(dose.id)
        run('mutate', 'alert', { key: dose.id, type: 'unconfirmed', medicine: dose.medicine.name, time: dose.time }).catch(() => shown.current.delete(dose.id))
      }
      if (data.session.role !== 'patient' || !preferences.notifications || window.Notification?.permission !== 'granted') continue
      const key = dose.id + ':' + (dose.snoozedUntil ?? 0)
      if (shown.current.has(key)) continue
      shown.current.add(key)
      const message = t('Due') + ' · ' + dose.medicine.name + ' · ' + dose.time
      if (preferences.speech) speak(message, locale).catch(() => {})
      navigator.serviceWorker?.getRegistration().then(registration => {
        if (registration) return registration.showNotification(t('Medicine Assistant'), { body: message, tag: key })
        new Notification(t('Medicine Assistant'), { body: message, tag: key })
      }).catch(() => {})
    }
  }, [data, doses, locale, now, preferences, run, t])
  return <Context.Provider value={{ data, error, load, run, now, today, doses, dosesFor: day => day === today ? doses : dosesFor(day), locale, t, preferences, mode, thresholds, install, setInstall, demo }}>{children}</Context.Provider>
}

export const useApp = () => useContext(Context)
