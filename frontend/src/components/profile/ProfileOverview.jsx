import { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import ProfilePage from '../../pages/ProfilePage';
import { employmentRows, referenceEducationRecord, referenceSections, sectionAnchor } from '../../lib/profileReference';
import { list } from '../../lib/profileEditor';
import { syncLinkedInConnections } from '../../lib/linkedinSync';
import { useSession } from '../../context/SessionContext';
import { clearApiResourceCache } from '../../hooks/useApiResource';
import ReferenceProfileEditor from './ReferenceProfileEditor';
import Icon from './ProfileIcon';
import SuccessRibbon from '../SuccessRibbon';

export default function ProfileOverview({ settings, preferences, onSaved }) {
  const { request } = useSession();
  const [notice, setNotice] = useState(null);
  function profileSaved(saved, prefs = preferences) { onSaved(saved, prefs); setNotice({ message: editing === 'linkedin' ? 'LinkedIn URL updated successfully.' : 'Your profile has been updated.' }); setEditing(null); }
  const [editing, setEditing] = useState(null), [busy, setBusy] = useState(false), [refreshing, setRefreshing] = useState(false), [feedback, setFeedback] = useState('');
  const [activeSection, setActiveSection] = useState('personal');
  const dialog = useRef(null), opener = useRef(null);
  const profile = settings?.profile || {};
  const { hash } = useLocation();
  const navigate = useNavigate();
  function scrollToSection(key) {
    setActiveSection(key);
    document.getElementById(sectionAnchor(key))?.scrollIntoView({ block: 'start', behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' });
  }
  useEffect(() => {
    const raw = hash.slice(1).replace(/^profile-/, ''), key = referenceSections.find(([id]) => id === raw || sectionAnchor(id) === raw)?.[0];
    if (!key) return;
    const frame = requestAnimationFrame(() => scrollToSection(key));
    return () => cancelAnimationFrame(frame);
  }, [hash]);
  useEffect(() => {
    function track() { let current = 'personal'; for (const [id] of referenceSections) if ((document.getElementById(sectionAnchor(id))?.getBoundingClientRect().top ?? Infinity) < 150) current = id; setActiveSection(current); }
    window.addEventListener('scroll', track, true); return () => window.removeEventListener('scroll', track, true);
  }, []);
  useEffect(() => {
    if (!editing) return;
    const element = dialog.current; element.showModal(); const overflow = document.body.style.overflow; document.body.style.overflow = 'hidden';
    return () => { element.close(); document.body.style.overflow = overflow; opener.current?.focus(); };
  }, [editing]);
  function edit(section, event) { opener.current = event.currentTarget; setEditing(section); setFeedback(''); }
  function editButton(section, label) { return <button aria-label={`Edit ${label}`} onClick={event => edit(section, event)} type="button"><Icon name="edit"/></button>; }
  async function refreshLinkedIn() {
    if (refreshing) return; setRefreshing(true); setFeedback('');
    try { const result = await syncLinkedInConnections(); clearApiResourceCache('linkedin-setup-status'); const saved = await request('/settings'); onSaved(saved, preferences); setFeedback(`LinkedIn connections refreshed. ${result.sync?.summary?.parsed || result.summary?.parsed || 0} connections processed.`); }
    catch (error) { setFeedback(error.message || 'Unable to refresh LinkedIn. Please try again.'); }
    finally { setRefreshing(false); }
  }
  const contacts = [['location', profile.location], ['mail', profile.email || settings.account?.email], ['phone', profile.phone], ['linkedin', profile.linkedin_url], ['link', profile.github_url], ['link', profile.website]].filter(([, value]) => value);
  return <div className="runr-profile-overview">
    <SuccessRibbon notice={notice} onClose={() => setNotice(null)}/><div className="runr-profile-layout"><div className="runr-profile-main">
      <div className="rp-privacy"><Icon name="secure"/><span>Your profile data is kept private and secure.</span><button aria-label="Profile privacy information" type="button" title="Only you can manage your profile. Runr uses your saved details for job matching and application preparation.">?</button></div>
      <main className="rp-profile-card">
        <nav aria-label="Profile overview sections">{referenceSections.map(([id, label]) => <a aria-current={activeSection === id ? 'location' : undefined} className={activeSection === id ? 'is-active' : ''} onClick={event => { if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return; event.preventDefault(); const nextHash = `#${sectionAnchor(id)}`; if (hash === nextHash) scrollToSection(id); else navigate({ hash: nextHash }); }} href={`#${sectionAnchor(id)}`} key={id}>{label}</a>)}</nav>
        <div className="rp-profile-sections">
          <section id="personal" className="runr-profile-identity"><div className="runr-profile-section-title"><h2>{profile.name || settings.account?.display_name || 'Your name'}</h2>{editButton('personal', 'personal details')}</div><div className="runr-profile-contact">{contacts.map(([icon, value], i) => <span key={i} title={value}><Icon name={icon}/>{['linkedin', 'link'].includes(icon) && /^https?:\/\//.test(value) ? <a href={value} rel="noreferrer" target="_blank">{value}</a> : <span>{value}</span>}</span>)}</div>{!contacts.length ? <button className="runr-profile-add" type="button" onClick={e => edit('personal', e)}>＋ Add personal information</button> : null}</section>
          <section id="education"><div className="runr-profile-section-title"><h2>Education</h2>{editButton('education', 'education')}</div><div className="runr-profile-timeline">{list(profile.education).map((entry, i) => <article key={i}>{entry.start_date || entry.end_date || entry.current || entry.period ? <div className="rp-timeline-dates">{[entry.start_date, entry.current ? 'Present' : entry.end_date].filter(Boolean).join(' ↔ ') || entry.period}</div> : null}<h3>{entry.institution || entry.school || 'Your institution'}</h3><p>{[referenceEducationRecord(entry).degree_type, referenceEducationRecord(entry).field].filter(Boolean).join(' in ')}</p>{entry.gpa ? <p>GPA: {entry.gpa}</p> : null}</article>)}</div>{!list(profile.education).length ? <button className="runr-profile-add" onClick={e => edit('education', e)} type="button">＋ Add Education</button> : null}</section>
          <section id="work-experience"><div className="runr-profile-section-title"><h2>Work Experience</h2>{editButton('experience', 'work experience')}</div><div className="runr-profile-timeline">{list(profile.recent_experience).map((entry, i) => <article key={i}>{entry.start_date || entry.start || entry.end_date || entry.current || entry.period ? <div className="rp-timeline-dates">{[entry.start_date || entry.start, entry.current ? 'Present' : entry.end_date || entry.end].filter(Boolean).join(' ↔ ') || entry.period}</div> : null}<h3>{entry.company || 'Your company'}</h3><p>{entry.title || entry.role}</p>{entry.description || entry.summary ? <p className="runr-profile-summary">{entry.description || entry.summary}</p> : null}{list(entry.bullets).length ? <ul>{list(entry.bullets).map((bullet, n) => <li key={n}>{bullet}</li>)}</ul> : null}</article>)}</div>{!list(profile.recent_experience).length ? <button className="runr-profile-add" onClick={e => edit('experience', e)} type="button">＋ Add Work Experience</button> : null}</section>
          <section id="skills"><div className="runr-profile-section-title"><h2>Skills</h2>{editButton('skills', 'skills')}</div><div className="runr-profile-tags">{list(profile.competencies).map((skill, i) => <span key={i}>{skill}</span>)}</div>{!list(profile.competencies).length ? <button className="runr-profile-add" onClick={e => edit('skills', e)} type="button">＋ Add skills</button> : null}</section>
          <section id="equal-employment"><div className="runr-profile-section-title"><h2>Equal Employment</h2>{editButton('employment', 'equal employment')}</div><dl className="profile-employment-summary">{employmentRows(profile.application_details).map(([question, answer]) => <div key={question}><dt>{question}</dt><dd><span>{answer || 'Not provided'}</span></dd></div>)}</dl></section>
        </div>
      </main>
    </div><aside className="rp-profile-actions" aria-label="Profile actions"><div className="rp-extension-card"><span aria-hidden="true">!</span><p>{profile.name && list(profile.education).length && list(profile.recent_experience).length && list(profile.competencies).length ? 'Your profile is complete. Install our Autofill extension to autofill your applications.' : 'Complete your profile to autofill your applications.'}</p>{profile.name && list(profile.education).length && list(profile.recent_experience).length && list(profile.competencies).length ? <a href="https://chromewebstore.google.com/detail/runr-assisted-apply/najcdfohhfgbjpbokhmmekkahghfhegp" target="_blank" rel="noreferrer">Install Extension</a> : <button type="button" onClick={e => edit('complete', e)}>Complete Profile</button>}</div><div className="rp-profile-tools"><Link to="/documents"><Icon name="folder"/><span>Manage My Resume</span><Icon name="chevron"/></Link><button type="button" onClick={e => edit('linkedin', e)}><Icon name="linkedin"/><span>Update Linkedin URL</span><Icon name="chevron"/></button><p>Update your LinkedIn URL here. Importing your private connections uses the Runr extension. <button disabled={refreshing} type="button" onClick={refreshLinkedIn}>{refreshing ? 'Syncing…' : 'Sync connections'}</button></p></div><p className="rp-refresh-feedback" role="status">{feedback}</p></aside></div>
    {editing ? <dialog ref={dialog} className={`runr-profile-editor ${editing === 'complete' ? 'runr-profile-editor--complete' : 'rp-reference-drawer'}`} aria-label={editing === 'complete' ? 'Fill profile' : 'Edit profile section'} onCancel={() => setEditing(null)} onClick={e => { if (e.target === e.currentTarget && e.clientX < e.currentTarget.getBoundingClientRect().left) setEditing(null); }}><header><button aria-label="Close profile editor" onClick={() => setEditing(null)} type="button"><Icon name="chevron"/></button><h2>{editing === 'complete' ? 'Fill your profile' : editing === 'linkedin' ? 'Update Linkedin URL' : referenceSections.find(([id]) => id === editing)?.[1]}</h2>{editing !== 'complete' ? <button className="profile-header-update" disabled={busy} form="profile-section-editor-form" type="submit">{busy ? 'UPDATING…' : 'UPDATE'}</button> : null}</header>{editing === 'complete' ? <ProfilePage completionFlow editor initialSection="personal" onBusy={setBusy} onSaved={profileSaved}/> : <ReferenceProfileEditor section={editing} settings={settings} onBusy={setBusy} onSaved={profileSaved} onRefresh={refreshLinkedIn} refreshing={refreshing}/>} {feedback ? <p className="rp-refresh-feedback" role="status">{feedback}</p> : null}</dialog> : null}
  </div>;
}
