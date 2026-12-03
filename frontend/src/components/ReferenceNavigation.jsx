import {NavLink, useLocation} from 'react-router-dom';
import {UserButton} from '@clerk/react';
import '../referenceExperience.css';
import {useProductGuidance} from './ProductGuidance';
import {SprintArtwork} from './GuidanceArtwork';
import {useSession} from '../context/SessionContext';
import {useEffect, useState} from 'react';

const links = [['/jobs','work_outline','Jobs'],['/explore','travel_explore','Explore'],['/documents','description','Resume'],['/profile','account_circle','Profile'],['/agent','smart_toy','Agent'],['/interview','forum','Interview']];
export function ReferenceSidebar({open, onClose, plan}) {
  const {openGuidance, hasSeen} = useProductGuidance();
  const tightQuery = '(min-width:768px) and (max-width:1599px), (min-width:768px) and (max-height:760px)';
  const [tight, setTight] = useState(() => window.matchMedia(tightQuery).matches);
  const [compactOverride, setCompactOverride] = useState(null);
  const compact = compactOverride ?? tight;
  useEffect(() => {
    const media = window.matchMedia(tightQuery);
    const update = () => { setTight(media.matches); setCompactOverride(null); };
    media.addEventListener('change', update);
    return () => media.removeEventListener('change', update);
  }, []);
  function navigate(event, to) {
    if (to === '/explore' && !hasSeen('announcement') && !event.ctrlKey && !event.metaKey && !event.shiftKey && event.button === 0) {
      event.preventDefault(); openGuidance('announcement');
    }
    onClose?.();
  }
  return <>
    {open ? <button className="reference-sidebar-backdrop" onClick={onClose} aria-label="Close navigation" type="button" /> : null}
    <aside className={`reference-sidebar ${open ? 'is-open' : ''}`} data-compact={compact ? 'true' : 'false'} aria-label="Main navigation">
      <NavLink className="reference-brand" to="/jobs" aria-label="runr." title="Runr Jobs" onClick={onClose}><span aria-hidden="true">↗</span><span className="reference-brand-name">runr.</span></NavLink>
      <button className="reference-sidebar-toggle" type="button" aria-label={compact ? 'Expand navigation' : 'Compact navigation'} title={compact ? 'Expand navigation' : 'Compact navigation'} aria-expanded={!compact} onClick={() => setCompactOverride(!compact)}><span className="material-symbols-outlined" aria-hidden="true">{compact ? 'keyboard_double_arrow_right' : 'keyboard_double_arrow_left'}</span></button>
      <nav>{links.map(([to,icon,label]) => <NavLink key={to} to={to} title={label} aria-label={label} onClick={event => navigate(event,to)} className={({isActive}) => isActive ? 'is-active' : ''}><span className="material-symbols-outlined" aria-hidden="true">{icon}</span><span className="reference-nav-label">{label}</span></NavLink>)}</nav>
      <div className="reference-sidebar__bottom">
        <button className="reference-autofill" type="button" aria-label="Smart Job Autofill" title="Smart Job Autofill" onClick={() => {onClose?.();openGuidance('autofill');}}><strong><span className="material-symbols-outlined" aria-hidden="true">bolt</span><span className="reference-nav-label">Smart Job Autofill</span></strong><small>Review your application and fill forms faster.</small></button>
        <button type="button" aria-label="Messages" title="Messages" onClick={() => {onClose?.();openGuidance('messages');}}><span className="material-symbols-outlined" aria-hidden="true">notifications</span><span className="reference-nav-label">Messages</span></button>
        <button type="button" aria-label="Feedback" title="Feedback" onClick={() => {onClose?.();openGuidance('feedback');}}><span className="material-symbols-outlined" aria-hidden="true">feedback</span><span className="reference-nav-label">Feedback</span></button>
        <button type="button" aria-label={plan === 'Runr Sprint' ? 'Runr Sprint' : 'Free Plan'} title={plan === 'Runr Sprint' ? 'Runr Sprint' : 'Free Plan'} onClick={() => {onClose?.();openGuidance('pricing');}}><span className="material-symbols-outlined" aria-hidden="true">diamond</span><span className="reference-nav-label">{plan === 'Runr Sprint' ? 'Runr Sprint' : 'Free Plan'}</span></button>
        <NavLink to="/settings" aria-label="Settings" title="Settings" onClick={onClose}><span className="material-symbols-outlined" aria-hidden="true">settings</span><span className="reference-nav-label">Settings</span></NavLink>
        <div className="reference-account"><UserButton /><NavLink to="/profile" onClick={onClose}>My account</NavLink></div>
      </div>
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
  return <header className="reference-top-header"><button className="reference-mobile-menu reference-icon-button" type="button" onClick={onOpen} aria-label="Open navigation">☰</button><h1>{title}</h1>{jobs ? <nav aria-label="Job views"><NavLink to="/jobs" className={pathname.startsWith('/jobs') ? 'is-active' : ''}>Recommended</NavLink><NavLink to="/saved-jobs">Liked</NavLink><NavLink to="/tracker">Applied</NavLink><NavLink to="/external-jobs">External</NavLink></nav> : null}<div className="reference-header-actions"><button type="button" className="reference-guidance-button" aria-label="Help and walkthroughs" title="Help and walkthroughs" onClick={() => openGuidance('help')}><span className="material-symbols-outlined" aria-hidden="true">help</span></button>{pathname.startsWith('/jobs') ? <div id="runr-header-search" className="reference-header-search" role="region" aria-label="Search jobs"/> : null}<button type="button" className="runr-upgrade-action" onClick={() => openGuidance('pricing')}><SprintArtwork/><span>{paid ? 'Manage Runr Sprint' : <>Upgrade to Sprint<span className="runr-upgrade-detail">: Move your search forward</span></>}</span></button></div></header>;
}
