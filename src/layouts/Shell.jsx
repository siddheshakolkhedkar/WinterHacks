import React, { useState } from 'react'
import { ArrowLeft, Bell, CalendarDays, House, LayoutGrid, Pill, ScanLine, Settings, Snowflake } from 'lucide-react'
import { NavLink, Outlet } from 'react-router-dom'
import { Button, Sheet } from '../components/ui.jsx'
import { ReminderPolicyDetails } from '../components/ColdCard.jsx'
import { useApp } from '../state/AppState.jsx'

const navigation = {
  patient: [['Home', '/patient', House], ['Check', '/check', ScanLine], ['Calendar', '/calendar', CalendarDays]],
  caregiver: [['Overview', '/caregiver', LayoutGrid], ['Calendar', '/calendar', CalendarDays], ['Medicines', '/medicines', Pill]],
}

export function BottomNav({ role, calendarAttention = false }) {
  const { t } = useApp()
  return <nav className="glass bottom-nav" aria-label={t('Main navigation')}>
    {navigation[role].map(([name, to, Icon]) => <NavLink key={name} to={to} end>
      <span className="nav-icon-wrap">
        <Icon size={20} aria-hidden />
        {name === 'Calendar' && calendarAttention && <span className="nav-dot" aria-label={t('Unresolved doses')} />}
      </span>
      <span>{t(name)}</span>
    </NavLink>)}
  </nav>
}

export function Shell({ title, back, plain = false, children }) {
  const { data, doses, mode, preferences, t, demo } = useApp()
  const [coldOpen, setColdOpen] = useState(false)
  const role = data?.session?.role
  const isPatient = role === 'patient'
  const unresolvedCount = isPatient ? doses.filter(d => ['due', 'unconfirmed'].includes(d.status)).length : 0

  return <main className={'app-shell ' + (!plain && role ? 'with-nav' : '')}>
    {(title || back || role) && <header className="app-header">
      <div className="header-left">
        {back && <Button to={back} variant="soft" className="icon-button" aria-label={t('Back')}><ArrowLeft size={21} /></Button>}
        {!back && demo && role && <span className="demo-badge">{t('Demo')}</span>}
      </div>
      {title && <h1>{t(title)}</h1>}
      <div className="header-right">
        {!plain && isPatient && mode !== 'normal' && <Button variant="soft" className="icon-button header-cold-btn"
          aria-label={t('Cold Wave Care is active')} onClick={() => setColdOpen(true)}><Snowflake size={18} /></Button>}
        {!plain && isPatient && !preferences.notifications && <Button to="/settings" variant="soft" className="icon-button"
          aria-label={t('Enable reminders')}><Bell size={18} /><span className="nav-dot" aria-hidden="true" /></Button>}
        {!plain && role && <Button to="/settings" variant="soft" className="icon-button" aria-label={t('Settings')}><Settings size={20} /></Button>}
      </div>
    </header>}
    {children ?? <Outlet />}
    {!plain && role && <BottomNav role={role} calendarAttention={unresolvedCount > 0} />}
    {coldOpen && <Sheet centered title={t('Cold Wave Care is active')} onClose={() => setColdOpen(false)}>
      <p>{t("You'll receive earlier reminders during cold weather.")}</p>
      <ReminderPolicyDetails />
      {data?.patient?.linked && <small>{t('Earlier family alerts are enabled according to your reminder policy.')}</small>}
      <Button variant="soft" onClick={() => setColdOpen(false)}>{t('Close')}</Button>
    </Sheet>}
  </main>
}
