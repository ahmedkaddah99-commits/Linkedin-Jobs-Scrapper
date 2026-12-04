import { createContext, lazy, Suspense, useContext, useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { useSession } from '../context/SessionContext';
import '../productGuidance.css';
import { guidanceArtwork, SprintArtwork } from './GuidanceArtwork';
import PromotionCenter, { SalePopup } from './promotions/PromotionCenter';
const PromotionPricing = lazy(() => import('./promotions/PromotionPricing'));

const PricingPage = lazy(() => import('../pages/PricingPage'));
const GuidanceContext = createContext(null);
export const useProductGuidance = () => useContext(GuidanceContext);

const tours = {
  jobs: [
    ['Find your next role', 'Search a title or select a company in the top ribbon. Choose a Job Function and refine location, experience and work model in the filters.', '/jobs', 'Find jobs'],
    ['Keep a useful search', 'Use the plus beside Saved Filters to name and save your criteria. Your account setup checklist links to your resume and extension.', '/jobs', 'View saved filters'],
    ['Prepare before you apply', 'Open a job to review the match evidence, tailor your resume and prepare a cover letter. You review every application before submitting.', '/documents', 'Manage resumes'],
  ],
  explore: [
    ['Describe the role you want', 'Enter a role, location and requirements. Interpret search converts your request into criteria you can review and edit. AI interpretation requires Runr Sprint.', '/explore', 'Open Explore'],
    ['Review before searching', 'Check the interpreted criteria and anything still needing your review. All Filters works on every plan. Find matching jobs opens your reviewed search.', '/explore', 'Review a search'],
    ['Pick up where you left off', 'History keeps your recent interpreted searches on this device. Open LinkedIn Connections when you want to manage your saved network.', '/explore#linkedin', 'Manage connections'],
  ],
  documents: [
    ['Start with your own resume', 'Upload a source resume and choose the primary resume used by Runr. Your files remain in your account library.', '/documents', 'Manage resumes'],
    ['Make each application specific', 'Open a job and choose Customize resume to create a draft against that role. Review changes before exporting.', '/jobs', 'Choose a job'],
  ],
  profile: [
    ['Keep your profile accurate', 'Review personal details, education, experience and skills. Use the edit action beside a section to update it.', '/profile', 'Review profile'],
    ['Connect your network', 'Saving your LinkedIn URL updates your profile. Importing private connections is a separate action through the connected Runr extension.', '/explore#linkedin', 'Manage connections'],
  ],
  agent: [
    ['Confirm your profile', 'Review your personal details, education, work history and skills before setting up your search.', '/profile', 'Review profile'],
    ['Refine your target role', 'Describe your target role, review the interpreted criteria and give the search a name. Nothing is saved until you choose Save my job search.', '/agent', 'Set up a search'],
    ['Assess your opportunities', 'Use the matching jobs and their evidence to judge your search. Runr does not invent a market-fit score.', '/jobs', 'Review matching jobs'],
    ['Activate application assistance', 'Install and connect the Runr extension to fill forms from your profile. You review and submit applications yourself.', '/apply-extension', 'Set up Autofill'],
    ['Choose your alerts', 'Manage saved searches and job alert preferences in Settings. Delivery depends on the availability shown there.', '/settings', 'Manage alerts'],
  ],
  interview: [
    ['Practice for your next interview', 'Filter original Runr exercises by topic and seniority, or enter a target company to keep your preparation focused.', '/interview', 'Browse exercises'],
    ['Learn at your pace', 'Read the question, open hints and reveal the solution when ready. Coding practice runs locally; progress is saved on this device.', '/interview', 'Start practicing'],
  ],
};

function GuidanceDialog({ title, wide, variant, onClose, children }) {
  const ref = useRef(null);
  useEffect(() => {
    const previous = document.activeElement;
    ref.current.showModal();
    return () => {
      const bounds = previous?.getBoundingClientRect?.();
      if (previous?.isConnected && bounds?.right > 0 && bounds?.left >= 0) previous.focus();
      else document.querySelector('.reference-guidance-button')?.focus();
    };
  }, []);
  return <dialog className={`runr-guidance runr-guidance--${variant} ${wide ? 'runr-guidance--wide' : ''}`} ref={ref} aria-labelledby="guidance-title" onCancel={event => { event.preventDefault(); onClose(); }} onClick={event => { if (event.target === event.currentTarget) onClose(); }}>
    <header><h2 id="guidance-title">{title}</h2><button type="button" aria-label="Close guide" onClick={onClose}><span aria-hidden="true">×</span></button></header>
    {children}
  </dialog>;
}

function FeedbackDraft() {
  const [category, setCategory] = useState('Bug report');
  const [details, setDetails] = useState('');
  const [status, setStatus] = useState('');
  function download(event) {
    event.preventDefault();
    const url = URL.createObjectURL(new Blob([`Runr feedback\nCategory: ${category}\n\n${details}`], {type:'text/plain'}));
    const link = document.createElement('a'); link.href = url; link.download = 'runr-feedback.txt'; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    setStatus('Feedback downloaded. It has not been sent.');
  }
  return <form className="runr-guidance__body runr-feedback-draft" onSubmit={download}><p>Prepare a feedback file to share with your support contact. Feedback delivery is not connected in Runr yet.</p><label>Category<select value={category} onChange={event => setCategory(event.target.value)}>{['Bug report','Feature request','User experience','Subscription','Other'].map(value => <option key={value}>{value}</option>)}</select></label><label>Details<textarea required maxLength={5000} rows={5} value={details} onChange={event => setDetails(event.target.value)} placeholder="Describe what happened and what you expected." /></label><button className="jobs-primary-button" type="submit" disabled={!details.trim()}>Download feedback</button>{status ? <p role="status">{status}</p> : null}</form>;
}

export default function ProductGuidanceProvider({ children, onOpenSettings }) {
  const { user, request } = useSession();
  const location = useLocation();
  const [overlay, setOverlay] = useState(null);
  const [previewRibbon, setPreviewRibbon] = useState(null);
  const [step, setStep] = useState(0);
  const memory = useRef(new Set());
  const previewVersion = useRef(0);
  const keyFor = id => `runr.guidance.v1:${user?.user_id || 'local'}:${id}`;
  function hasSeen(id) {
    try { return memory.current.has(keyFor(id)) || localStorage.getItem(keyFor(id)) === 'seen'; }
    catch { return memory.current.has(keyFor(id)); }
  }
  function remember(id) {
    memory.current.add(keyFor(id));
    try { localStorage.setItem(keyFor(id), 'seen'); } catch { /* This visit still remembers dismissal. */ }
  }
  function openGuidance(id, options = {}) {
    setStep(0); const version = ++previewVersion.current;
    if (id === 'promotion-preview' || id === 'promotion-ribbon-preview') {
      setOverlay({id:'help', loadingPromotion:true});
      request('/promotions/preview').then(result => {
        if (version !== previewVersion.current) return;
        if (!result.campaign) { setOverlay({id:'help', promotionError:'No active promotion is available.'}); return; }
        if (id === 'promotion-ribbon-preview') { setPreviewRibbon(result.campaign); setOverlay(null); }
        else setOverlay({id, campaign:result.campaign});
      }).catch(() => version === previewVersion.current && setOverlay({id:'help', promotionError:'Unable to load the promotion. Please try again.'}));
      return;
    }
    setOverlay({id, ...options});
  }
  function openSettings(tab) { setOverlay(null); onOpenSettings?.(tab); }
  function close() {
    previewVersion.current += 1;
    if (overlay?.id === 'promotion-pricing') window.dispatchEvent(new CustomEvent('runr:promotion-action', {detail:'pricing_exit'}));
    if (overlay?.id === 'announcement' || overlay?.id === 'hidden') remember(overlay.id);
    if (overlay?.id === 'tour') window.dispatchEvent(new CustomEvent('runr:promotion-action', {detail:'tour_exit'}));
    if (overlay?.parent) setOverlay(overlay.parent);
    else setOverlay(null);
  }
  useEffect(() => { previewVersion.current += 1; setOverlay(null); }, [location.pathname, location.search]);
  const page = location.pathname.split('/')[1];
  const tour = tours[page] || tours.jobs;
  const id = overlay?.id;
  const title = id === 'promotion-pricing' ? 'Runr Sprint promotion details' : id === 'announcement' ? 'Meet your Runr search assistant' : id === 'autofill' ? 'Less typing. More time for your next move.' : id === 'messages' ? 'Messages & updates' : id === 'feedback' ? 'Feedback & support' : id === 'pricing' ? 'Choose your Runr plan' : id === 'upgrade' ? 'Take your search further with Runr Sprint' : id === 'hidden' ? 'Find jobs at the source' : id === 'tour' ? 'Your Runr walkthrough' : 'Get more from Runr';
  const value = { openGuidance, hasSeen, remember };
  return <GuidanceContext.Provider value={value}>{children}<PromotionCenter overlayOpen={Boolean(overlay)} previewCampaign={previewRibbon} onClosePreview={() => setPreviewRibbon(null)} onPricing={(campaign, options = {}) => openGuidance('promotion-pricing', {campaign, ...options})}/>{id === 'promotion-preview' ? <SalePopup campaign={overlay.campaign} onClose={close} onDetails={() => setOverlay({id:'promotion-pricing', campaign:overlay.campaign, preview:true})}/> : null}{overlay && id !== 'promotion-preview' ? <GuidanceDialog key={id} variant={id} title={title} wide={id === 'pricing'} onClose={close}>
    {id === 'announcement' ? <div className="runr-guidance__body"><div className="runr-guidance__features">{[['intro-aistar-light.svg','Find your fit','Describe your ideal role, then review matching criteria.'],['intro-job.svg','Keep your search','Save the roles and searches you want to come back to.'],['intro-chatbot.svg','Make it yours','Tailor your resume and prepare a cover letter for a role.'],['intro-24h.svg','Stay in control','Review every draft and application before submitting.']].map(([icon,heading,text]) => <article key={heading}><img className="runr-guidance__feature-icon" src={guidanceArtwork(icon)} alt="" aria-hidden="true" /><h3>{heading}</h3><p>{text}</p></article>)}</div><Link className="jobs-primary-button runr-guidance__primary" to="/agent" onClick={() => { remember('announcement'); setOverlay(null); }}>Try it now</Link></div> : null}
    {id === 'autofill' ? <div className="runr-guidance__body"><p>Save time filling application forms from your saved profile. Install Runr Apply, connect your account, then review the filled form before submitting.</p><img className="runr-guidance__illustration runr-guidance__illustration--autofill" src={guidanceArtwork('autofill.png')} alt="Application autofill preview" /><a className="jobs-primary-button runr-guidance__primary" href="https://chromewebstore.google.com/detail/runr-assisted-apply/najcdfohhfgbjpbokhmmekkahghfhegp" target="_blank" rel="noreferrer">Enable Runr Autofill</a><Link className="jobs-text-link" to="/apply-extension">Connection setup guide</Link></div> : null}
    {id === 'messages' ? <div className="runr-guidance__body"><img className="runr-guidance__empty-artwork" src={guidanceArtwork('messages-empty.svg')} alt="" aria-hidden="true" /><p className="runr-guidance__lead">Keep up with your applications.</p><p>Runr does not have an in-app message inbox yet. Review application status in Tracker and choose email alert preferences in Settings.</p><div className="runr-guidance__actions"><Link className="jobs-primary-button" to="/tracker">Open Tracker</Link><button type="button" className="jobs-outline-button" onClick={() => openSettings('alerts')}>Manage job alerts</button></div></div> : null}
    {id === 'feedback' ? <FeedbackDraft/> : null}
    {id === 'promotion-pricing' ? <Suspense fallback={<p role="status">Loading offer…</p>}><PromotionPricing campaign={overlay.campaign} onClose={close} onAction={event => !overlay.preview && request('/promotions/events', {method:'POST', body:{campaign_id:overlay.campaign.campaign_id,event,placement:'pricing'}}).catch(() => undefined)}/></Suspense> : null}
    {id === 'pricing' ? <div className="runr-guidance__body"><Suspense fallback={<p role="status">Loading plans…</p>}><PricingPage/></Suspense></div> : null}
    {id === 'upgrade' ? <div className="runr-guidance__body"><SprintArtwork animated className="runr-guidance__sprint-hero" /><p className="runr-guidance__lead">Turn a description of your ideal role into a search you can use.</p><p>Runr Sprint includes AI search interpretation. Review the current features, allowances and prices before choosing a plan.</p><button type="button" className="jobs-primary-button runr-guidance__primary" onClick={() => setOverlay({id:'pricing', parent:overlay})}>Compare Runr plans</button><button type="button" className="jobs-text-link" onClick={close}>Keep exploring</button></div> : null}
    {id === 'hidden' ? <div className="runr-guidance__body"><SprintArtwork className="runr-guidance__sprint-hero" /><p className="runr-guidance__lead">Look directly at employer career sites.</p><p>Hidden Jobs filters the catalog to postings sourced from employer career websites and hiring platforms. A posting may also appear on other job boards. This filter is available on every Runr plan.</p><img className="runr-guidance__illustration runr-guidance__illustration--hidden" src={guidanceArtwork('hidden-jobs.jpg')} alt="Illustrative employer-job preview" /><small className="runr-guidance__preview-caption">Illustrative preview; use the filter to see current Runr jobs.</small>{overlay.onContinue ? <button type="button" className="jobs-primary-button runr-guidance__primary" onClick={() => { remember('hidden'); overlay.onContinue(); setOverlay(null); }}>Show employer-sourced jobs</button> : <Link className="jobs-primary-button runr-guidance__primary" to="/jobs">Open Jobs filters</Link>}</div> : null}
    {id === 'tour' ? <div className="runr-guidance__body"><p className="runr-guidance__eyebrow">Step {step + 1} of {tour.length}</p><progress aria-label="Walkthrough progress" max={tour.length} value={step+1}/><h3 className="runr-guidance__lead">{tour[step][0]}</h3><p>{tour[step][1]}</p><Link className="jobs-text-link" to={tour[step][2]} onClick={() => setOverlay(null)}>{tour[step][3]} →</Link><footer className="runr-guidance__actions"><button className="jobs-outline-button" type="button" disabled={step === 0} onClick={() => setStep(step-1)}>Back</button><button className="jobs-primary-button" type="button" onClick={() => step === tour.length-1 ? close() : setStep(step+1)}>{step === tour.length-1 ? 'Done' : 'Next'}</button></footer></div> : null}
    {id === 'help' ? <div className="runr-guidance__body runr-guidance__menu">{overlay.promotionError ? <p role="alert">{overlay.promotionError}</p> : null}<button type="button" disabled={overlay.loadingPromotion} onClick={() => openGuidance('promotion-preview')}>{overlay.loadingPromotion ? 'Loading promotion…' : 'Preview current promotion'}</button><button type="button" disabled={overlay.loadingPromotion} onClick={() => openGuidance('promotion-ribbon-preview')}>Preview promotion ribbon</button><button type="button" onClick={() => openGuidance('tour')}>Walk me through this page</button><button type="button" onClick={() => openGuidance('announcement')}>Meet the Runr assistant</button><button type="button" onClick={() => openGuidance('autofill')}>How Autofill works</button><button type="button" onClick={() => openGuidance('hidden')}>How Hidden Jobs works</button><Link to="/profile">Review my profile</Link><Link to="/apply-extension">Extension setup guide</Link><button type="button" onClick={() => openGuidance('feedback')}>Prepare feedback</button></div> : null}
  </GuidanceDialog> : null}</GuidanceContext.Provider>;
}
