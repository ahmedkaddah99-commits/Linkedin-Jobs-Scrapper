import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useSession } from '../../context/SessionContext';
import { useApiResource, clearApiResourceCache } from '../../hooks/useApiResource';
import { getLinkedInConnectionsStatus, syncLinkedInConnections, LINKEDIN_CONNECTIONS_URL } from '../../lib/linkedinSync';
import './jobsReferenceSidebar.css';
import SuccessRibbon from '../SuccessRibbon';

export default function LinkedInSetup({ settings, onSettings, status, refreshStatus, extension, onExtension }) {
  const { request } = useSession();
  const [notice, setNotice] = useState(null);
  const [url, setUrl] = useState(settings?.profile?.linkedin_url || ''), [busy, setBusy] = useState(''), [error, setError] = useState('');
  useEffect(() => { setUrl(settings?.profile?.linkedin_url || ''); }, [settings?.profile?.linkedin_url]);
  async function save(event) {
    event.preventDefault(); setBusy('save'); setError('');
    try {
      const parsed = new URL(url);
      if (!/(^|\.)linkedin\.com$/i.test(parsed.hostname) || !/^\/in\/[^/]+/.test(parsed.pathname) || parsed.protocol !== 'https:') throw new Error('Enter your LinkedIn profile URL, such as https://www.linkedin.com/in/your-name.');
      const saved = await request('/settings', { method:'PUT', body:{ profile:{ linkedin_url:url.trim() }, profile_edited_fields:['linkedin_url'] } });
      onSettings?.(saved); clearApiResourceCache('settings'); setNotice({ message:'LinkedIn URL updated successfully.' });
    } catch (e) { setError(e.message || 'Unable to update your LinkedIn URL.'); } finally { setBusy(''); }
  }
  async function sync() {
    setBusy('sync'); setError('');
    try {
      const result = await syncLinkedInConnections();
      await refreshStatus({ showLoading:false });
      const checked = await getLinkedInConnectionsStatus(); onExtension?.(checked.sync?.extension_connected === true ? 'connected' : 'disconnected');
      clearApiResourceCache('linkedin-setup-status');
      setNotice({ message:`Connections refreshed. ${result.sync?.summary?.parsed || result.summary?.parsed || 0} connections processed.` });
    } catch (e) { setError(e.message || 'Unable to refresh your connections.'); } finally { setBusy(''); }
  }
  return <div className="runr-linkedin-setup"><SuccessRibbon notice={notice} onClose={()=>setNotice(null)}/>
    <form onSubmit={save}><label>LinkedIn URL<input aria-label="LinkedIn profile URL" type="url" value={url} onChange={e=>setUrl(e.target.value)} placeholder="https://www.linkedin.com/in/your-name" required disabled={Boolean(busy)}/></label><button type="submit" disabled={Boolean(busy) || !settings}>{busy === 'save' ? 'Updating…' : 'Update URL'}</button></form>
    <p>Your saved contacts help you find connections at hiring companies.</p>
    {extension !== 'connected' ? <p><Link to="/settings/assisted-apply">Connect the Runr extension</Link> to sync your LinkedIn network.</p> : null}
    <p><a href={LINKEDIN_CONNECTIONS_URL} target="_blank" rel="noreferrer">Open LinkedIn</a> and stay signed in, then refresh.</p>
    <button className="jobs-primary-button" type="button" disabled={Boolean(busy) || status?.can_sync === false} onClick={sync}>{busy === 'sync' ? 'Refreshing…' : status?.last_sync_at ? 'Sync connections' : 'Import connections'}</button>
    {status?.last_sync_at ? <small>Last refreshed {new Date(status.last_sync_at).toLocaleString()}</small> : null}
    {status?.can_sync === false && status.next_sync_at ? <small>Next refresh {new Date(status.next_sync_at).toLocaleString()}</small> : null}
    {error ? <p role="alert">{error}</p> : null}
  </div>;
}

export function ExploreLinkedInSetup() {
  const { request } = useSession();
  const settings = useApiResource(()=>request('/settings'),[],{cacheKey:'settings',staleMs:30000});
  const status = useApiResource(()=>request('/referrals/import/status'),[],{cacheKey:'linkedin-setup-status',staleMs:30000});
  const [extension,setExtension] = useState('checking');
  useEffect(()=>{let active=true;getLinkedInConnectionsStatus().then(r=>{if(active)setExtension(r.sync?.extension_connected === true ? 'connected':'disconnected');}).catch(()=>{if(active)setExtension('unavailable');});return()=>{active=false;};},[]);
  return <details id="linkedin" className="explore-linkedin-card"><summary><span>in</span><strong>LinkedIn Connections</strong><small>{status.data?.connection_count ? `${status.data.connection_count} connections saved` : 'Add your LinkedIn URL'}</small></summary><div>{settings.error || status.error ? <p role="alert">Unable to check your LinkedIn connection. <button type="button" onClick={()=>{settings.refresh();status.refresh();}}>Retry</button></p> : null}<LinkedInSetup settings={settings.data} onSettings={settings.setData} status={status.data} refreshStatus={status.refresh} extension={extension} onExtension={setExtension}/></div></details>;
}
