import React from 'react'
import { ArrowLeft, CalendarDays, House, LayoutGrid, Pill, ScanLine, Settings } from 'lucide-react'
import { NavLink, Outlet } from 'react-router-dom'
import { Button } from '../components/ui.jsx'
import { useApp } from '../state/AppState.jsx'

const navigation = {
  patient: [['Home', '/patient', House], ['Check', '/check', ScanLine], ['Calendar', '/calendar', CalendarDays]],
  caregiver: [['Overview', '/caregiver', LayoutGrid], ['Calendar', '/calendar', CalendarDays], ['Medicines', '/medicines', Pill]],
}

export function BottomNav({ role }) {
  const { t } = useApp()
  return <nav className="glass bottom-nav" aria-label="Main navigation">
    {navigation[role].map(([name, to, Icon]) => <NavLink key={name} to={to} end><Icon size={20} aria-hidden /><span>{t(name)}</span></NavLink>)}
  </nav>
}

export function Shell({ title, back, plain = false, children }) {
  const { data, t, demo } = useApp()
  const role = data?.session?.role
  return <main className={'app-shell ' + (!plain && role ? 'with-nav' : '')}>
    {(title || back || role) && <header className="app-header">
      {back && <Button to={back} variant="soft" className="icon-button" aria-label={t('Back')}><ArrowLeft size={21} /></Button>}
      {title && <h1>{t(title)}</h1>}
      {!plain && role && <Button to="/settings" variant="soft" className="icon-button settings-button" aria-label={t('Settings')}><Settings size={20} /></Button>}
    </header>}
    {demo && role && <p className="demo-caption">{t('Demo workspace')}</p>}
    {children ?? <Outlet />}
    {!plain && role && <BottomNav role={role} />}
  </main>
}
