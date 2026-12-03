import {NavLink, useLocation} from 'react-router-dom';
import {UserButton} from '@clerk/react';
import '../referenceExperience.css';
import {useProductGuidance} from './ProductGuidance';
import {useSession} from '../context/SessionContext';

const links = [['/jobs','work_outline','Jobs'],['/explore','travel_explore','Explore'],['/documents','description','Resume'],['/profile','account_circle','Profile'],['/agent','smart_toy','Agent'],['/interview','forum','Interview']];
export function ReferenceSidebar({open, onClose, plan}) {
  const {openGuidance, hasSeen} = useProductGuidance();
  function navigate(event, to) {
    if (to === '/explore' && !hasSeen('announcement') && !event.ctrlKey && !event.metaKey && !event.shiftKey && event.button === 0) {
      event.preventDefault(); openGuidance('announcement');
    }
    onClose?.();
  }
  return <>
    {open ? <button className="reference-sidebar-backdrop" onClick={onClose} aria-label="Close navigation" type="button" /> : null}
    <aside className={`reference-sidebar ${open ? 'is-open' : ''}`} aria-label="Main navigation">
      <NavLink className="reference-brand" to="/jobs" onClick={onClose}><span aria-hidden="true">↗</span>runr.</NavLink>
      <nav>{links.map(([to,icon,label]) => <NavLink key={to} to={to} onClick={event => navigate(event,to)} className={({isActive}) => isActive ? 'is-active' : ''}><span className="material-symbols-outlined" aria-hidden="true">{icon}</span>{label}</NavLink>)}</nav>
      <div className="reference-sidebar__bottom"><button className="reference-autofill" type="button" onClick={() => {onClose?.();openGuidance('autofill');}}><strong><span className="material-symbols-outlined" aria-hidden="true">bolt</span>Smart Job Autofill</strong><small>Review your application and fill forms faster.</small></button><button type="button" onClick={() => {onClose?.();openGuidance('messages');}} title="Messages & updates"><span className="material-symbols-outlined" aria-hidden="true">notifications</span>Messages</button><button type="button" onClick={() => {onClose?.();openGuidance('feedback');}} title="Feedback & support"><span className="material-symbols-outlined" aria-hidden="true">feedback</span>Feedback</button><button type="button" onClick={() => {onClose?.();openGuidance('pricing');}}><span className="material-symbols-outlined" aria-hidden="true">diamond</span>{plan === 'Runr Sprint' ? 'Runr Sprint' : 'Free Plan'}</button><NavLink to="/settings" onClick={onClose}><span className="material-symbols-outlined" aria-hidden="true">settings</span>Settings</NavLink><div className="reference-account"><UserButton /><NavLink to="/profile" onClick={onClose}>My account</NavLink></div></div>
    </aside>
  </>;
}
export function ReferenceTopHeader({onOpen}) {
  const {pathname} = useLocation();
  const {openGuidance} = useProductGuidance();
  const {user} = useSession();
  const paid = ['runr_pro','pro','launch','momentum','scale','business'].includes(String(user?.plan_id || '').toLowerCase());
  const jobs = pathname.startsWith('/jobs') || pathname.startsWith('/external-jobs') || pathname === '/tracker' || pathname === '/saved-jobs';
  const title = jobs ? 'JOBS' : pathname.startsWith('/documents') ? 'RESUME' : pathname === '/profile' ? 'PROFILE' : pathname === '/refer' ? 'CONNECTIONS' : pathname === '/settings' ? 'SETTINGS' : pathname === '/pricing' ? 'PLANS' : pathname === '/interview' ? 'INTERVIEW' : pathname === '/explore' ? 'EXPLORE' : pathname === '/agent' ? 'AGENT' : 'WORKSPACE';
  return <header className="reference-top-header"><button className="reference-mobile-menu reference-icon-button" type="button" onClick={onOpen} aria-label="Open navigation">☰</button><h1>{title}</h1>{jobs ? <nav aria-label="Job views"><NavLink to="/jobs" className={pathname.startsWith('/jobs') ? 'is-active' : ''}>Recommended</NavLink><NavLink to="/saved-jobs">Liked</NavLink><NavLink to="/tracker">Applied</NavLink><NavLink to="/external-jobs">External</NavLink></nav> : null}<div className="reference-header-actions"><button type="button" className="reference-guidance-button" aria-label="Help and walkthroughs" title="Help and walkthroughs" onClick={() => openGuidance('help')}><span className="material-symbols-outlined" aria-hidden="true">help</span></button>{pathname.startsWith('/jobs') ? <div id="runr-header-search" className="reference-header-search" role="region" aria-label="Search jobs"/> : null}<button type="button" className="runr-upgrade-action" onClick={() => openGuidance('pricing')}><span className="material-symbols-outlined" aria-hidden="true">bolt</span><span>{paid ? 'Manage Runr Sprint' : <>Upgrade to Sprint<span className="runr-upgrade-detail">: Move your search forward</span></>}</span></button></div></header>;
}
