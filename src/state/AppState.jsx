import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { dateKey, getDoses, istDateKey, mapBackendDose, policy } from '../domain/medication.js'
import { applyColdWaveStatus } from '../domain/reminders.js'
import { languages, translate } from '../i18n/index.js'
import { demo, service } from '../services/api.js'
import { speak } from '../services/browser.js'
import { subscribeToPush, syncPushSubscription, unsubscribeFromPush } from '../services/pushNotifications.js'

const Context = createContext()
const localeKey = 'medimitra.locale'

export function AppProvider({ children }) {
  const [locale, updateLocale] = useState(() => {
    try {
      const saved = localStorage.getItem(localeKey)
      if (Object.hasOwn(languages, saved)) return saved
    } catch { /* The browser may block localStorage. */ }
    return 'en'
  })
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [now, setNow] = useState(() => new Date())
  const [install, setInstall] = useState(null)
  const [issuedInvite, setIssuedInvite] = useState(null)
  const [todayDoses, setTodayDoses] = useState(null)
  const [dosesLoading, setDosesLoading] = useState(false)
  const [dosesError, setDosesError] = useState('')
  const [lastStockUpdate, setLastStockUpdate] = useState(null)
  const [pushSession, setPushSession] = useState(null)
  const [pushError, setPushError] = useState(null)
  const [speech, setSpeech] = useState(null)
  const snapshot = useRef(null)
  const queue = useRef(Promise.resolve())
  const shown = useRef(new Set())
  const doseSeq = useRef(0)
  const pushSeq = useRef(0)
  const pushBusy = useRef(false)

  const syncTodayDoses = useCallback(async patientId => {
    if (demo || !patientId) {
      doseSeq.current += 1
      setTodayDoses(null)
      setDosesLoading(false)
      setDosesError('')
      return null
    }
    const seq = ++doseSeq.current
    setDosesLoading(true)
    try {
      const res = await service.todayDoses(patientId)
      if (seq === doseSeq.current) {
        setTodayDoses(res)
        setDosesError('')
      }
      return res
    } catch (failure) {
      if (seq === doseSeq.current) {
        if (failure.status === 401 && snapshot.current?.session) {
          const signedOut = { ...snapshot.current, session: null, patient: null, caregiver: null,
            invitations: [], medicines: [], records: {}, alerts: [] }
          snapshot.current = signedOut
          setData(signedOut)
          setTodayDoses(null)
          setLastStockUpdate(null)
          setIssuedInvite(null)
        } else {
          setDosesError(failure.message || 'Could not load today’s doses.')
        }
      }
      return null
    } finally {
      if (seq === doseSeq.current) setDosesLoading(false)
    }
  }, [])
  const run = useCallback((method, ...args) => {
    const result = queue.current.then(async () => {
      function update(next) {
        snapshot.current = next
        setData(next)
        setError('')
        setIssuedInvite(current => {
          if (!current || !next.session || next.session.id !== current.sessionId) return null
          if (next.patient?.id !== current.patientId || demo) return current
          return next.invitations.some(invite => invite.id === current.secret.id && invite.status === 'valid') ? current : null
        })
      }
      try {
        if (method === 'refresh') {
          if (!snapshot.current?.session) return snapshot.current
          const id = snapshot.current.patient?.id
          try {
            update(await service.load(id))
          } catch (failure) {
            if (!id || ![401, 404].includes(failure.status)) throw failure
            update(await service.load())
          }
          if (!demo) await syncTodayDoses(snapshot.current?.patient?.id)
          return snapshot.current
        }
        if (method === 'setColdWave') {
          const [patientId, active] = args
          if (snapshot.current?.patient?.id !== patientId) throw new Error('The selected patient has changed.')
          const status = await service.setColdWave(patientId, active)
          const current = snapshot.current
          update({ ...current, preferences: applyColdWaveStatus(current.preferences, status) })
          try { update(await service.load(patientId)) }
          catch (failure) {
            if (failure.status === 401) throw failure
            throw new Error('The workspace could not refresh. Retry the refresh to check the saved data.')
          }
          return status
        }
        if (['confirmDose', 'skipDose', 'snoozeDose'].includes(method)) {
          const response = await service[method](...args)
          if (response?.dose) {
            setTodayDoses(current => current && {
              ...current, doses: current.doses.map(item => item.id === response.dose.id ? response.dose : item),
            })
          }
          if (response?.stock_update) setLastStockUpdate(response.stock_update)
          if (snapshot.current?.patient?.id) {
            await syncTodayDoses(snapshot.current.patient.id)
            const refreshed = await service.load(snapshot.current.patient.id).catch(() => null)
            if (refreshed) update(refreshed)
          }
          return response
        }
        if (!demo && method === 'signOut') await unsubscribeFromPush().catch(() => {})
        const response = await service[method](...args)
        const next = method === 'createInvitation' ? response.workspace : response
        update(next)
        if (method === 'createInvitation') {
          setIssuedInvite({ sessionId: next.session?.id, patientId: next.patient?.id, secret: response.invitation })
        } else if (['authenticate', 'accept', 'signOut', 'demo', 'revokeInvitation'].includes(method)) {
          setIssuedInvite(null)
        }
        if (method === 'signOut' || !next.session) {
          doseSeq.current += 1
          setTodayDoses(null)
          setDosesError('')
          setLastStockUpdate(null)
        } else if (!demo && ['load', 'authenticate', 'accept', 'savePatient'].includes(method)) {
          await syncTodayDoses(next.patient?.id)
        }
        return next
      } catch (failure) {
        if (!demo && failure.status === 401 && method !== 'authenticate' && snapshot.current?.session) {
          const signedOut = { ...snapshot.current, session: null, patient: null, caregiver: null,
            invitations: [], medicines: [], records: {}, alerts: [] }
          update(signedOut)
          doseSeq.current += 1
          setTodayDoses(null)
          setDosesError('')
          setLastStockUpdate(null)
          setIssuedInvite(null)
        }
        throw failure
      }
    })
    queue.current = result.catch(() => {})
    return result
  }, [syncTodayDoses])
  const load = useCallback(() => run('load').catch(failure => setError(failure.message)), [run])
  useEffect(() => { load() }, [load])
  const hasSession = Boolean(data?.session)
  const sessionId = data?.session?.id
  useEffect(() => {
    if (demo || !sessionId) { setPushSession(null); setPushError(null); return }
    let active = true
    let syncing = false
    async function sync() {
      if (syncing || pushBusy.current || document.visibilityState === 'hidden') return
      syncing = true
      const seq = ++pushSeq.current
      try {
        const result = await syncPushSubscription()
        if (active && seq === pushSeq.current) {
          setPushSession(result.status === 'synced' ? sessionId : null)
          setPushError(null)
        }
      } catch (failure) {
        if (active && seq === pushSeq.current) setPushError({ sessionId, message: failure.message })
      } finally {
        syncing = false
      }
    }
    sync()
    window.addEventListener('focus', sync)
    document.addEventListener('visibilitychange', sync)
    navigator.serviceWorker?.addEventListener('controllerchange', sync)
    return () => {
      active = false
      window.removeEventListener('focus', sync)
      document.removeEventListener('visibilitychange', sync)
      navigator.serviceWorker?.removeEventListener('controllerchange', sync)
    }
  }, [sessionId])
  async function setPushEnabled(enabled) {
    if (pushBusy.current) return
    pushBusy.current = true
    pushSeq.current += 1
    setPushError(null)
    try {
      if (!enabled) {
        try { await unsubscribeFromPush() }
        finally { setPushSession(null) }
        return
      }
      const result = await subscribeToPush()
      if (result.status !== 'subscribed') throw new Error(({ denied: 'Browser notifications are blocked.',
        default: 'Browser notification permission was not granted.',
        unconfigured: 'Browser notifications are not configured.' })[result.status] || 'Browser notifications are unavailable here.')
      setPushSession(sessionId)
    } finally {
      pushBusy.current = false
    }
  }
  const speechKey = sessionId ? `medicine.speech.${sessionId}` : null
  useEffect(() => {
    if (demo || !speechKey) return
    try {
      const saved = localStorage.getItem(speechKey)
      setSpeech(saved === null ? null : { key: speechKey, enabled: saved === 'true' })
    }
    catch { setSpeech(null) }
  }, [speechKey])
  function setSpeechEnabled(enabled) {
    if (!speechKey) return
    setSpeech({ key: speechKey, enabled })
    try { localStorage.setItem(speechKey, String(enabled)) } catch { /* Retain the in-memory preference. */ }
  }
  const awaitingPatient = data?.session?.role === 'caregiver' && data.invitations.some(invite =>
    invite.status === 'valid' && invite.expires > now.getTime())
  useEffect(() => {
    if (demo || !hasSession) return
    function refresh() {
      if (document.visibilityState !== 'hidden') run('refresh').catch(() => {})
    }
    window.addEventListener('focus', refresh)
    const timer = awaitingPatient ? setInterval(refresh, 15000) : undefined
    return () => {
      window.removeEventListener('focus', refresh)
      clearInterval(timer)
    }
  }, [hasSession, awaitingPatient, run])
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
  const savedPreferences = data?.preferences ?? {}
  const preferences = demo ? savedPreferences : { ...savedPreferences,
    notifications: Boolean(sessionId && pushSession === sessionId),
    speech: speechKey && speech?.key === speechKey ? speech.enabled : Boolean(savedPreferences.speech),
  }
  function setLocale(next) {
    if (!Object.hasOwn(languages, next)) return
    updateLocale(next)
    try { localStorage.setItem(localeKey, next) } catch { /* Keep the selection for this page. */ }
  }
  const t = useCallback(key => translate(locale, key), [locale])
  const mode = preferences.mode === 'weather' ? (data?.weatherCold ? 'cold' : 'normal') : preferences.mode ?? 'normal'
  const thresholds = demo ? data?.policy?.[mode] ?? policy[mode] ?? policy.normal : {
    escalation: preferences.escalation_minutes ?? policy.normal.escalation,
    stockDays: preferences.stock_warning_days ?? policy.normal.stockDays,
  }
  const dosesFor = day => getDoses(demo ? data?.medicines ?? [] : [], data?.records ?? {}, day, now)
  const today = demo ? dateKey(now) : istDateKey(now)
  const activeToday = !demo && todayDoses?.patient_id === data?.patient?.id && todayDoses?.local_date === today
  const doses = activeToday
    ? todayDoses.doses.map(item => mapBackendDose(item, now, data.medicines))
    : !demo
      ? []
      : dosesFor(today).map(dose => {
          if (dose.status === 'due' && now.getTime() >= dose.starts + thresholds.escalation * 60000) return { ...dose, status: 'unconfirmed' }
          return dose
        })
  useEffect(() => { document.documentElement.lang = locale }, [locale])
  useEffect(() => {
    if (!demo || !data?.session) { shown.current.clear(); return }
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
        if (registration) return registration.showNotification('MediMitra', { body: message, tag: key })
        new Notification('MediMitra', { body: message, tag: key })
      }).catch(() => {})
    }
  }, [data, doses, locale, now, preferences, run, t])
  const invitationSecret = issuedInvite && data?.session && issuedInvite.sessionId === data.session.id
    && issuedInvite.patientId === data.patient?.id ? issuedInvite.secret : null
  return <Context.Provider value={{ data, error, load, run, now, today, doses, dosesLoading, dosesError, lastStockUpdate, setPushEnabled,
    pushError: pushError?.sessionId === sessionId ? pushError?.message : '', setSpeechEnabled,
    dosesFor: day => day === today ? doses : dosesFor(day), locale, setLocale, t, preferences, mode, thresholds, install, setInstall, demo, invitationSecret }}>{children}</Context.Provider>
}

export const useApp = () => useContext(Context)
