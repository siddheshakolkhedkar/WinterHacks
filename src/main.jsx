import React from 'react'
import { createRoot } from 'react-dom/client'
import { HashRouter, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import '@fontsource/poppins/latin-300.css'
import '@fontsource/poppins/latin-400.css'
import '@fontsource/poppins/latin-500.css'
import '@fontsource/poppins/latin-600.css'
import '@fontsource/noto-sans-devanagari/400.css'
import '@fontsource/noto-sans-devanagari/600.css'
import './styles/global.css'
import { Button, GlassCard, Notice } from './components/ui.jsx'
import Landing from './landing/Landing.jsx'
import { Shell } from './layouts/Shell.jsx'
import { Auth, Invitation, RoleChoice } from './screens/Auth.jsx'
import Calendar from './screens/Calendar.jsx'
import Caregiver, { PatientSetup } from './screens/Caregiver.jsx'
import CheckScreen from './screens/Check.jsx'
import Home from './screens/Home.jsx'
import Medicines from './screens/Medicines.jsx'
import Settings from './screens/Settings.jsx'
import { AppProvider, useApp } from './state/AppState.jsx'

function Guard({ role, manage = false, children }) {
  const { data, error, load } = useApp()
  if (!data) return <Shell plain title="Medicine Assistant"><GlassCard>
    {error ? <><Notice>{error}</Notice><Button onClick={load}>Retry</Button></> : <p role="status">Loading workspace…</p>}
  </GlassCard></Shell>
  const current = data.session?.role
  if (!current) return <Navigate replace to="/start" />
  if ((role && current !== role) || (manage && current === 'patient' && data.patient?.linked)) return <Navigate replace to={'/' + current} />
  return children
}

function SettingsRoute() {
  const { data } = useApp()
  return <Shell plain title="Settings" back={'/' + data.session.role}><Settings /></Shell>
}

function MedicinesRoute() {
  const { data } = useApp()
  const patient = data.session.role === 'patient'
  return <Shell title="Medicines" plain={patient} back={patient ? '/settings' : undefined}><Medicines /></Shell>
}

function Pair() {
  const navigate = useNavigate()
  return <Shell plain title="Pairing code" back="/settings"><GlassCard><form className="form-stack" onSubmit={event => {
    event.preventDefault()
    const token = new FormData(event.currentTarget).get('code').trim()
    if (token) navigate('/invite/' + encodeURIComponent(token))
  }}><label>Temporary pairing code<input name="code" required autoCapitalize="characters" /></label><Button type="submit">Find invitation</Button></form></GlassCard></Shell>
}

function App() {
  const { pathname } = useLocation()
  React.useEffect(() => { window.scrollTo(0, 0) }, [pathname])
  return <Routes>
    <Route path="/" element={<Landing />} />
    <Route path="/start" element={<RoleChoice />} />
    <Route path="/auth/patient" element={<Auth key="patient" role="patient" />} />
    <Route path="/auth/caregiver" element={<Auth key="caregiver" role="caregiver" />} />
    <Route path="/invite/:token" element={<Invitation />} />
    <Route path="/patient" element={<Guard role="patient"><Shell><Home /></Shell></Guard>} />
    <Route path="/check" element={<Guard role="patient"><Shell title="Check"><CheckScreen /></Shell></Guard>} />
    <Route path="/calendar" element={<Guard><Shell title="Calendar"><Calendar /></Shell></Guard>} />
    <Route path="/caregiver" element={<Guard role="caregiver"><Shell><Caregiver /></Shell></Guard>} />
    <Route path="/patient-setup" element={<Guard role="caregiver"><Shell title="Patient setup" back="/caregiver"><PatientSetup /></Shell></Guard>} />
    <Route path="/medicines" element={<Guard manage><MedicinesRoute /></Guard>} />
    <Route path="/settings" element={<Guard><SettingsRoute /></Guard>} />
    <Route path="/pair" element={<Guard role="patient"><Pair /></Guard>} />
    <Route path="*" element={<Navigate replace to="/" />} />
  </Routes>
}

createRoot(document.getElementById('root')).render(<HashRouter><AppProvider><App /></AppProvider></HashRouter>)
