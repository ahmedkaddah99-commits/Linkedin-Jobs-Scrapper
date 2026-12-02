import {NavLink, useLocation} from 'react-router-dom';
import {UserButton} from '@clerk/react';
import '../referenceExperience.css';

const links = [['/jobs','work_outline','Jobs'],['/explore','travel_explore','Explore'],['/documents','description','Resume'],['/profile','account_circle','Profile'],['/agent','smart_toy','Agent'],['/interview','forum','Interview'],['/refer','group','Connections']];
export function ReferenceSidebar({open, onClose, plan}) {
  return <>
    {open ? <button className="reference-sidebar-backdrop" onClick={onClose} aria-label="Close navigation" type="button" /> : null}
    <aside className={`reference-sidebar ${open ? 'is-open' : ''}`} aria-label="Main navigation">
      <NavLink className="reference-brand" to="/jobs" onClick={onClose}><span aria-hidden="true">↗</span>runr.</NavLink>
      <nav>{links.map(([to,icon,label]) => <NavLink key={to} to={to} onClick={onClose} className={({isActive}) => isActive ? 'is-active' : ''}><span className="material-symbols-outlined" aria-hidden="true">{icon}</span>{label}</NavLink>)}</nav>
      <div className="reference-sidebar__bottom"><NavLink className="reference-autofill" to="/apply-extension" onClick={onClose}><strong><span className="material-symbols-outlined" aria-hidden="true">bolt</span>Smart Job Autofill</strong><small>Review your application and fill forms faster.</small></NavLink><NavLink to="/pricing" onClick={onClose}><span className="material-symbols-outlined" aria-hidden="true">diamond</span>{plan === 'Runr Sprint' ? 'Runr Sprint' : 'Free Plan'}</NavLink><NavLink to="/settings" onClick={onClose}><span className="material-symbols-outlined" aria-hidden="true">settings</span>Settings</NavLink><div className="reference-account"><UserButton /><NavLink to="/profile" onClick={onClose}>My account</NavLink></div></div>
    </aside>
  </>;
}
export function ReferenceTopHeader({onOpen}) {
  const {pathname} = useLocation();
  const jobs = pathname.startsWith('/jobs') || pathname.startsWith('/external-jobs') || pathname === '/tracker' || pathname === '/saved-jobs';
  const title = jobs ? 'JOBS' : pathname.startsWith('/documents') ? 'RESUME' : pathname === '/profile' ? 'PROFILE' : pathname === '/refer' ? 'CONNECTIONS' : pathname === '/settings' ? 'SETTINGS' : pathname === '/pricing' ? 'PLANS' : pathname === '/interview' ? 'INTERVIEW' : pathname === '/explore' ? 'EXPLORE' : pathname === '/agent' ? 'AGENT' : 'WORKSPACE';
  return <header className="reference-top-header"><button className="reference-mobile-menu reference-icon-button" type="button" onClick={onOpen} aria-label="Open navigation">☰</button><h1>{title}</h1>{jobs ? <nav aria-label="Job views"><NavLink to="/jobs" className={pathname.startsWith('/jobs') ? 'is-active' : ''}>Recommended</NavLink><NavLink to="/saved-jobs">Liked</NavLink><NavLink to="/tracker">Applied</NavLink><NavLink to="/external-jobs">External</NavLink></nav> : null}</header>;
}
