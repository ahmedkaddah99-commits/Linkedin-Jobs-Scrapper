import {useEffect, useState} from 'react';
import {Link} from 'react-router-dom';
const defaults = {instant:false,digest:false,instant_limit:1,digest_frequency:'daily',filter_set_id:''};
export default function JobAlertPreferences({request, onClose}) {
  const [preferences,setPreferences] = useState(defaults), [searches,setSearches] = useState([]);
  const [loading,setLoading] = useState(true), [busy,setBusy] = useState(false), [error,setError] = useState(''), [message,setMessage] = useState('');
  const [available,setAvailable] = useState(false), [deliveryError,setDeliveryError] = useState('');
  const [attempt,setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    setLoading(true); setError('');
    Promise.all([request('/job-alerts'), request('/personalized-jobs/filter-sets')]).then(([result,filters]) => {
      if (!active) return;
      setPreferences({...defaults,...result.preferences}); setSearches(filters.filter_sets || []);
      setAvailable(Boolean(result.delivery_available)); setDeliveryError(result.last_error || '');
    }).catch(e => {if (active) setError(e.message || 'Unable to load alert preferences.');}).finally(() => {if (active) setLoading(false);});
    return () => {active = false;};
  }, [request,attempt]);
  async function save() {
    setBusy(true);setError('');setMessage('');
    try {const result = await request('/job-alerts',{method:'PUT',body:preferences});setPreferences({...defaults,...result.preferences});setAvailable(Boolean(result.delivery_available));setMessage(result.delivery_available ? 'Alert preferences saved.' : 'Preferences saved. Email delivery will begin when the sender is connected.');}
    catch(e){setError(e.message || 'Unable to save alert preferences. Please retry.');}
    finally{setBusy(false);}
  }
  const change = (key,value) => {setMessage('');setPreferences(previous => ({...previous,[key]:value}));};
  if (loading) return <p role="status">Loading alert preferences…</p>;
  return <div className="job-alert-preferences">
    <p>Receive new jobs matching your saved search. These emails are separate from application-status inbox sync.</p>
    {!available ? <p className="runr-settings-coming-note" role="status">Email delivery is awaiting sender configuration. Your preferences can be saved.</p> : null}
    <label className="preparation-field">Saved search<select value={preferences.filter_set_id} onChange={event => change('filter_set_id',event.target.value)}><option value="">Active saved search</option>{searches.map(search => <option key={search.filter_set_id} value={search.filter_set_id}>{search.name || 'Saved search'}</option>)}</select></label>
    <p><Link to="/jobs" onClick={onClose}>Review or create a saved search</Link></p>
    {[["instant","Instant Job Alerts","Check for new matches every ten minutes. Choose your maximum daily email frequency."],["digest","Digest Job Alerts","Collect new matching jobs into a daily or weekly email."]].map(([key,title,description]) => <section className="runr-settings-alert" key={key}><h2>{title}</h2><div><label htmlFor={`alert-${key}`}>Enable {title}<small>{description}</small></label><button id={`alert-${key}`} type="button" role="switch" aria-label={`Enable ${title}`} aria-checked={preferences[key]} disabled={busy} onClick={() => change(key,!preferences[key])} className="runr-settings-switch"><span /></button></div><div><label htmlFor={`frequency-${key}`}>Job Alerts Frequency</label><select id={`frequency-${key}`} value={key === 'instant' ? preferences.instant_limit : preferences.digest_frequency} disabled={busy || !preferences[key]} onChange={event => change(key === 'instant' ? 'instant_limit' : 'digest_frequency',key === 'instant' ? Number(event.target.value) : event.target.value)}>{key === 'instant' ? [1,2,5].map(count => <option key={count} value={count}>Up to {count} email{count > 1 ? 's' : ''}/day</option>) : [['daily','Daily'],['weekly','Weekly']].map(([value,label]) => <option key={value} value={value}>{label}</option>)}</select></div></section>)}
    <small>Schedules use UTC. Every email includes an unsubscribe link. Turning alerts off stops future deliveries.</small>
    {deliveryError ? <p role="status">{deliveryError}</p> : null}
    {error ? <p role="alert">{error} <button type="button" onClick={() => setAttempt(value => value + 1)}>Reload preferences</button></p> : null}
    {message ? <p role="status">{message}</p> : null}
    <button className="jobs-primary-button" type="button" disabled={busy} onClick={save}>{busy ? 'Saving…' : 'Save alert preferences'}</button>
  </div>;
}
