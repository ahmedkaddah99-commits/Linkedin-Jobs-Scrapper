import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useSession } from '../../context/SessionContext';
import { useApiResource } from '../../hooks/useApiResource';
import { getLinkedInConnectionsStatus, RUNR_ASSISTED_APPLY_EXTENSION_ID } from '../../lib/linkedinSync';
import LinkedInSetup from './LinkedInSetup';
import './jobsReferenceSidebar.css';

export default function AccountSetupPanel({ children }) {
  const { request } = useSession();
  const [extension, setExtension] = useState('checking');
  const settings = useApiResource(()=>request('/settings'),[],{cacheKey:'settings',staleMs:30000});
  const preference = useApiResource(()=>request('/resume-preference'),[],{cacheKey:'resume-preference',staleMs:30000});
  const linkedin = useApiResource(()=>request('/referrals/import/status'),[],{cacheKey:'linkedin-setup-status',staleMs:30000});
  useEffect(()=>{
    let active=true;
    const check=()=>{getLinkedInConnectionsStatus().then(result=>{if(active)setExtension(result.sync?.extension_connected === true ? 'connected':'disconnected');}).catch(()=>{if(active)setExtension('unavailable');});linkedin.refresh({showLoading:false}).catch(()=>{});};
    check(); window.addEventListener('focus',check);
    return()=>{active=false;window.removeEventListener('focus',check);};
  },[linkedin.refresh]);
  const completed = [Boolean(preference.data?.asset_id), extension === 'connected', Boolean(linkedin.data?.last_sync_at)].filter(Boolean).length;
  return <aside aria-label="Account setup" className="jobs-setup-rail">
    {children}
    <section className="jobs-setup-checklist" aria-label="Quick access and tools">
      <header><span aria-hidden="true">✧</span><h2>Make the most of Runr</h2></header>
      <div className="jobs-setup-checklist__body"><div className="jobs-setup-progress"><progress aria-label="Account setup progress" max="3" value={completed}/><strong>{Math.round(completed/3*100)}%</strong></div>
      <details><summary><span className={preference.data?.asset_id?'is-done':''}>{preference.data?.asset_id?'✓':'1'}</span>Customize Your Resume</summary><div><p>Review and edit your resume before applying.</p><Link className="jobs-primary-button" to={preference.data?.asset_id ? `/documents/assets/${encodeURIComponent(preference.data.asset_id)}/edit` : '/documents'}>Customize resume</Link>{preference.error?<p role="alert">Unable to check your resume.</p>:null}</div></details>
      <details><summary><span className={extension==='connected'?'is-done':''}>{extension==='connected'?'✓':'2'}</span>Enable Autofill Extension</summary><div><p>{extension==='connected'?'The Runr extension is connected.':'Fill applications with your saved profile.'}</p><a className="jobs-primary-button" href={`https://chromewebstore.google.com/detail/runr-assisted-apply/${RUNR_ASSISTED_APPLY_EXTENSION_ID}`} target="_blank" rel="noreferrer">{extension==='connected'?'View extension':'Install extension'}</a><Link to="/settings/assisted-apply">{extension==='connected'?'Connection settings':'Connect to Runr'}</Link></div></details>
      <details><summary><span className={linkedin.data?.last_sync_at?'is-done':''}>{linkedin.data?.last_sync_at?'✓':'3'}</span>LinkedIn Connections</summary><div>{linkedin.error?<p role="alert">Unable to check your connections. <button type="button" onClick={()=>linkedin.refresh()}>Retry</button></p>:null}<LinkedInSetup settings={settings.data} onSettings={settings.setData} status={linkedin.data} refreshStatus={linkedin.refresh} extension={extension} onExtension={setExtension}/></div></details>
      </div>
    </section>
  </aside>;
}
