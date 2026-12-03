import {useState} from 'react';
import {useNavigate} from 'react-router-dom';
import {useSession} from '../context/SessionContext';
import AllJobFilters from '../components/personalized/AllJobFilters';
import {INITIAL_PERSONALIZED_JOB_FILTERS, hasSelectedJobFunction, toPersonalizedJobsFilterPayload} from '../lib/personalizedJobsApi';
import {jobFilterSummary} from '../lib/jobFilterSummary';
import '../explore.css';
import { ExploreLinkedInSetup } from '../components/personalized/LinkedInSetup';
import {useProductGuidance} from '../components/ProductGuidance';

export default function ExplorePage({agent = false}) {
  const {openGuidance} = useProductGuidance();
  const {request,user} = useSession(), navigate = useNavigate();
  const historyKey = `runr.search-history.v1:${user?.user_id || 'local'}`;
  const [intro,setIntro] = useState(agent),[prompt,setPrompt] = useState(''),[filters,setFilters] = useState(INITIAL_PERSONALIZED_JOB_FILTERS),[open,setOpen] = useState(false);
  const [busy,setBusy] = useState(false),[error,setError] = useState(''),[unhandled,setUnhandled] = useState([]),[historyOpen,setHistoryOpen] = useState(false);
  const [history,setHistory] = useState(() => {try{return JSON.parse(localStorage.getItem(historyKey) || '[]');}catch{return [];}});
  const [name,setName] = useState('My job search'),[saved,setSaved] = useState(false);
  const examples = ['Remote product manager roles in Germany','Entry-level data analyst jobs posted in the last week','Full-time consulting roles in the United States above $80k'];
  async function interpret(){
    setBusy(true);setError('');setSaved(false);
    try{const result = await request('/job-discovery/interpret',{method:'POST',body:{prompt},timeoutMs:120000});const next={...INITIAL_PERSONALIZED_JOB_FILTERS,...result.filters};setFilters(next);setUnhandled(result.unhandled || []);const entries=[{prompt,filters:next},...history.filter(h => h.prompt !== prompt)].slice(0,10);setHistory(entries);try{localStorage.setItem(historyKey,JSON.stringify(entries));}catch{setError('Search interpreted, but history could not be saved on this device.');}}
    catch(e){setError(e.message || 'Unable to interpret this search. Choose criteria in All Filters.');}
    finally{setBusy(false);}
  }
  async function useSearch(){
    if(!agent){navigate('/jobs',{state:{jobFilters:filters}});return;}
    setBusy(true);setError('');
    try{await request('/personalized-jobs/filter-sets',{method:'POST',body:{name,filters:toPersonalizedJobsFilterPayload(filters)}});setSaved(true);}
    catch(e){setError(e.message || 'Unable to save this search. Please retry.');}
    finally{setBusy(false);}
  }
  if(intro) return <section className="explore-agent-intro"><span aria-hidden="true">✦</span><h1>Your personal job-search assistant</h1><p>Tell Runr what you are looking for. Review the criteria, save your search and choose job alerts when you are ready.</p><button className="jobs-primary-button" type="button" onClick={() => setIntro(false)}>Start setting up my search</button><button className="jobs-text-link" type="button" onClick={() => openGuidance('tour')}>See how your search works</button><small>You review every application before it is sent.</small></section>;
  return <section className="explore-page"><header><span>{agent ? 'Set up your search' : 'Explore'}</span><button type="button" className="jobs-outline-button" onClick={() => setHistoryOpen(!historyOpen)}>History</button></header>{historyOpen ? <aside className="explore-history"><h2>Recent searches on this device</h2>{history.length ? history.map((entry,index) => <button type="button" key={index} onClick={() => {setPrompt(entry.prompt);setFilters(entry.filters);setHistoryOpen(false);}}>{entry.prompt}</button>) : <p>No recent searches yet.</p>}</aside> : null}{!agent ? <ExploreLinkedInSetup/> : null}<div className="explore-prompt"><span className="explore-spark" aria-hidden="true">✦</span><h1>What is your next ideal role?</h1><div className="explore-prompt-box"><small className="runr-explore-promotion"><span>Describe your search, then review the interpreted criteria.</span><button type="button" onClick={() => openGuidance(['runr_pro','pro','launch','momentum','scale','business'].includes(String(user?.plan_id || '').toLowerCase()) ? 'pricing' : 'upgrade')}>{['runr_pro','pro','launch','momentum','scale','business'].includes(String(user?.plan_id || '').toLowerCase()) ? 'View plan' : 'Explore Sprint'}</button></small><label className="sr-only" htmlFor="ideal-role-prompt">Your ideal role</label><textarea id="ideal-role-prompt" maxLength={2000} value={prompt} onChange={event => setPrompt(event.target.value)} placeholder="Search by role, industry, skills, location or requirements" rows={3} /><div className="explore-prompt-actions"><button className="jobs-outline-button" type="button" onClick={() => setOpen(true)}>All Filters</button><button className="jobs-primary-button" type="button" disabled={busy || prompt.trim().length < 3} onClick={interpret}>{busy ? 'Interpreting…' : 'Interpret search'}</button></div></div><div className="explore-examples">{examples.map(example => <button type="button" key={example} onClick={() => setPrompt(example)}>{example}</button>)}</div><p className="explore-plan-note">AI interpretation is included in Runr Sprint. All Filters is available with any plan.</p>{jobFilterSummary(filters).length ? <section className="explore-review"><h2>Review your search criteria</h2><div className="explore-chips">{jobFilterSummary(filters).map((tag,index) => <span key={index}>{tag.label}</span>)}</div><button className="jobs-text-link" type="button" onClick={() => setOpen(true)}>Edit criteria</button>{unhandled.length ? <div><strong>Still needs your review</strong><ul>{unhandled.map((value,index) => <li key={index}>{value}</li>)}</ul></div> : null}{agent ? <label>Search name<input maxLength={120} value={name} onChange={event => setName(event.target.value)} /></label> : null}<button className="jobs-primary-button" type="button" disabled={busy || !hasSelectedJobFunction(filters) || (agent && !name.trim())} onClick={useSearch}>{agent ? 'Save my job search' : 'Find matching jobs'}</button>{!hasSelectedJobFunction(filters) ? <p>Choose a Job Function in All Filters before searching.</p> : null}{saved ? <div role="status"><p>Your job search is saved.</p><button className="jobs-outline-button" type="button" onClick={() => navigate('/jobs',{state:{jobFilters:filters}})}>View matching jobs</button><button className="jobs-text-link" type="button" onClick={() => navigate('/settings')}>Configure job alerts</button></div> : null}</section> : null}{error ? <p role="alert" className="preparation-error">{error}</p> : null}</div>{open ? <AllJobFilters filters={filters} request={request} onApply={async next => {setFilters(next);setOpen(false);setSaved(false);return true;}} onClose={() => setOpen(false)} /> : null}</section>;
}
