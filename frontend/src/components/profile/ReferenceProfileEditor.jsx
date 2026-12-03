import { useEffect, useRef, useState } from 'react';
import { useSession } from '../../context/SessionContext';
import { list, profileWithResumeDefaults } from '../../lib/profileEditor';
import { authorizationBases, countryAuthorization, countryFlags, moveRecord, personalDraft, personalPayload, referenceEducationPayload, referenceEducationRecord, referenceQuestions, workCountries, yesNo } from '../../lib/profileReference';
import { getAllCountryOptions, loadCityOptions } from '../../lib/locationOptions';
import { RecordHeader, ReferenceField, ReferenceInput, ReferenceMonth, ReferenceSelect, ReferenceSkills } from './ReferenceProfileFields';
import Icon from './ProfileIcon';

const countries = getAllCountryOptions();
const degreeTypes = ['High School', 'Associate', 'B.A.', 'B.Sc.', 'B.S.', 'B.Eng.', 'BBA', 'M.A.', 'M.Sc.', 'M.S.', 'M.Eng.', 'MBA', 'Ph.D.', 'Doctorate', 'Other'];
const jobTypes = ['Full-time', 'Part-time', 'Contract', 'Internship', 'Temporary', 'Volunteer', 'Self-employed', 'Apprenticeship'];
const sectionKeys = { personal: ['first_name', 'middle_name', 'last_name', 'name', 'email', 'phone', 'phone_type', 'phone_country_code', 'address_line', 'country', 'state', 'city', 'county', 'postal_code', 'location', 'linkedin_url', 'github_url', 'website'], education: ['education'], experience: ['recent_experience'], skills: ['competencies'], employment: ['application_details'], linkedin: ['linkedin_url'] };

function CompanyField({ value, onChange, savedCompanies }) {
  const { request } = useSession();
  const [query, setQuery] = useState(''), [options, setOptions] = useState([]);
  useEffect(() => {
    if (query.trim().length < 2) { setOptions([]); return; }
    let active = true;
    const timer = setTimeout(() => { request(`/personalized-jobs/companies?q=${encodeURIComponent(query)}`).then(result => { if (active) setOptions(list(result.companies).map(company => company.name).filter(Boolean)); }).catch(() => { if (active) setOptions([]); }); }, 250);
    return () => { active = false; clearTimeout(timer); };
  }, [query, request]);
  return <ReferenceSelect label="Company" required searchable creatable placeholder="Enter your company" value={value} onChange={onChange} onSearch={setQuery} options={[...new Set([...options, ...savedCompanies])]} />;
}

export default function ReferenceProfileEditor({ section, settings, onSaved, onBusy, onRefresh, refreshing }) {
  const { request } = useSession();
  const [profile, setProfile] = useState(() => personalDraft(profileWithResumeDefaults(settings)));
  const [error, setError] = useState(''), [saving, setSaving] = useState(false), [cities, setCities] = useState([]);
  const [collapsed, setCollapsed] = useState([]);
  const dragged = useRef(null), alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  useEffect(() => { onBusy?.(saving); return () => onBusy?.(false); }, [saving, onBusy]);
  useEffect(() => { let current = true; const country = countries.find(c => c.label === profile.country); if (country) loadCityOptions(country.value).then(next => { if (current) setCities(next); }).catch(() => { if (current) setCities([]); }); else setCities([]); return () => { current = false; }; }, [profile.country]);
  function update(patch) { setProfile(old => ({ ...old, ...patch })); setError(''); }
  function changeRecord(key, index, patch) { update({ [key]: list(profile[key]).map((old, i) => i === index ? { ...old, ...patch } : old) }); }
  function answer(key, value) { update({ application_details: { ...profile.application_details, [key]: value } }); }
  function authorize(country, key, value) {
    const details = profile.application_details || {}, next = { ...countryAuthorization(details, country), [key]: value };
    if (key === 'citizen') { next.authorized = value === 'Yes' ? 'Yes' : ''; next.requires_sponsorship = value === 'Yes' ? 'No' : ''; next.basis = value === 'Yes' ? 'Citizen' : ''; }
    if (key === 'authorized' && value === 'No') next.basis = 'Not currently authorized';
    if (key === 'authorized' && value === 'Yes' && next.basis === 'Not currently authorized') next.basis = '';
    update({ application_details: { ...details, work_authorizations: { ...details.work_authorizations, [country]: next }, ...(country === 'United States' ? { us_citizen: next.citizen || '', us_work_authorized: next.authorized || '', requires_sponsorship: next.requires_sponsorship || '' } : {}) } });
  }
  async function save(e) {
    e.preventDefault(); if (saving) return;
    for (const entry of section === 'education' ? list(profile.education) : section === 'experience' ? list(profile.recent_experience) : []) {
      if (entry.start_date && !/^\d{4}-(0[1-9]|1[0-2])$/.test(entry.start_date) || entry.end_date && !/^\d{4}-(0[1-9]|1[0-2])$/.test(entry.end_date)) { setError('Enter dates in YYYY-MM format.'); return; }
      if (!entry.current && entry.start_date && entry.end_date && entry.start_date > entry.end_date) { setError('End date must be after the start date.'); return; }
    }
    if (section === 'employment' && !list(profile.application_details?.work_countries).length) { setError('Choose at least one country where you want to work.'); return; }
    if (section === 'personal' && (!profile.country?.trim() || !profile.city?.trim())) { setError('Enter your country and city.'); return; }
    if (section === 'education' && list(profile.education).map(referenceEducationRecord).some(entry => !entry.institution?.trim() || !entry.field?.trim() || !entry.degree_type?.trim())) { setError('Enter the school, major and degree type for each education.'); return; }
    if (section === 'experience' && list(profile.recent_experience).some(entry => !(entry.title || entry.role)?.trim() || !entry.company?.trim() || !entry.job_type?.trim())) { setError('Enter the job title, company and job type for each work experience.'); return; }
    setSaving(true); setError('');
    const draft = section === 'personal' ? personalPayload(profile) : profile;
    const patch = Object.fromEntries(sectionKeys[section].filter(key => key in draft).map(key => [key, draft[key]]));
    if (section === 'education') patch.education = list(profile.education).map(referenceEducationPayload);
    try { const saved = await request('/settings', { method: 'PUT', body: { profile: patch, profile_edited_fields: Object.keys(patch) } }); onSaved(saved); }
    catch (failure) { if (alive.current) setError(failure.message || 'Unable to save. Please try again.'); }
    finally { if (alive.current) setSaving(false); }
  }
  const input = (label, key, props = {}) => <ReferenceInput label={label} value={profile[key]} onChange={value => update({ [key]: value })} {...props}/>;
  function records(key, label) {
    const entries = list(profile[key]);
    return <>{entries.map((raw, i) => {
      const entry = key === 'education' ? referenceEducationRecord(raw) : raw;
      const change = patch => changeRecord(key, i, key === 'education' ? referenceEducationPayload({ ...entry, ...patch }) : { ...entry, ...patch });
      const move = to => { update({ [key]: moveRecord(entries, i, to) }); setCollapsed([]); };
      return <section className={`rp-record ${dragged.current === i ? 'is-dragging' : ''}`} key={i} onDragOver={e => { if (dragged.current !== null) e.preventDefault(); }} onDrop={e => { e.preventDefault(); if (dragged.current !== null) { update({ [key]: moveRecord(entries, dragged.current, i) }); dragged.current = null; setCollapsed([]); } }}>
        <RecordHeader label={label} index={i} length={entries.length} onRemove={() => { update({ [key]: entries.filter((_, n) => n !== i) }); setCollapsed([]); }} onMove={move} onDragStart={e => { dragged.current = i; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', String(i)); }} onDragEnd={() => { dragged.current = null; }}/>
        <button className="rp-record-toggle" type="button" aria-label={`${collapsed.includes(i) ? 'Expand' : 'Collapse'} ${label.toLowerCase()} ${i + 1}`} aria-expanded={!collapsed.includes(i)} onClick={() => setCollapsed(old => old.includes(i) ? old.filter(n => n !== i) : [...old, i])}>{collapsed.includes(i) ? '⌄' : '⌃'}</button>
        {!collapsed.includes(i) ? <div className="rp-record-fields">{key === 'education' ? <>
          <ReferenceSelect label="School Name" required searchable creatable placeholder="Enter your school name" options={[...new Set(entries.map(record => record.institution || record.school).filter(Boolean))]} value={entry.institution} onChange={institution => change({ institution })}/>
          <div className="rp-grid rp-grid--three"><ReferenceSelect label="Major" required searchable creatable placeholder="Enter your major" options={[...new Set(entries.map(record => record.field || record.field_of_study).filter(Boolean))]} value={entry.field} onChange={field => change({ field })}/><ReferenceSelect label="Degree Type" required searchable creatable value={entry.degree_type} options={degreeTypes} onChange={degree_type => change({ degree_type })}/><ReferenceInput label="GPA" placeholder="Enter your GPA" value={entry.gpa} onChange={gpa => change({ gpa })}/></div>
        </> : <>
          <ReferenceSelect label="Job Title" required searchable creatable placeholder="Enter your job title" options={[...new Set(entries.map(record => record.title || record.role).filter(Boolean))]} value={entry.title || entry.role} onChange={title => change({ title, role: title })}/>
          <CompanyField value={entry.company} savedCompanies={entries.map(record => record.company).filter(Boolean)} onChange={company => change({ company })}/>
          <div className="rp-grid"><ReferenceSelect label="Job Type" required value={entry.job_type || ''} placeholder="Select job type" options={jobTypes} onChange={job_type => change({ job_type })}/><ReferenceInput label="Location" value={entry.location} onChange={location => change({ location })}/></div>
        </>}
          <div className="rp-grid"><ReferenceMonth label="Start Date" value={entry.start_date || ''} max={entry.current ? undefined : entry.end_date} onChange={start_date => change({ start_date, period: '' })}/><div><ReferenceMonth label="End Date" value={entry.end_date || ''} min={entry.start_date} disabled={Boolean(entry.current)} onChange={end_date => change({ end_date, period: '' })}/><label className="rp-current"><input type="checkbox" checked={Boolean(entry.current)} onChange={e => change({ current: e.target.checked, end_date: e.target.checked ? '' : entry.end_date })}/>I currently {key === 'education' ? 'study' : 'work'} here</label></div></div>
          {entry.period && !entry.start_date && !entry.end_date ? <p className="rp-legacy-period">Dates from resume: {entry.period}</p> : null}
          {key === 'recent_experience' ? <><ReferenceField label="Experience Summary"><textarea rows="3" value={entry.description || entry.summary || ''} onChange={e => change({ description: e.target.value })}/></ReferenceField><div className="rp-bullets"><span>Job Description</span>{list(entry.bullets).map((bullet, n) => <div key={n}><span aria-hidden="true">•</span><textarea rows="2" aria-label={`Work experience ${i + 1} bullet point ${n + 1}`} value={bullet} onChange={e => { const bullets = list(entry.bullets).map((old, j) => j === n ? e.target.value : old); change({ bullets, bulletsText: bullets.join('\n') }); }}/><button type="button" aria-label={`Remove work experience ${i + 1} bullet point ${n + 1}`} onClick={() => { const bullets = list(entry.bullets).filter((_, j) => n !== j); change({ bullets, bulletsText: bullets.join('\n') }); }}>×</button></div>)}<button className="rp-add" type="button" onClick={() => { const bullets = [...list(entry.bullets), '']; change({ bullets, bulletsText: bullets.join('\n') }); }}>＋ Bullet points</button></div></> : null}
        </div> : null}
      </section>;
    })}<button className="rp-add rp-add-record" type="button" onClick={() => update({ [key]: [...entries, key === 'education' ? { institution: '', field: '', degree_title: '', start_date: '', end_date: '' } : { title: '', company: '', job_type: '', start_date: '', end_date: '', bullets: [] }] })}>＋ Add {label}</button></>;
  }
  return <form id="profile-section-editor-form" className={`rp-editor-form rp-editor-form--${section}`} onSubmit={save}>
    <div className="rp-sync-hint"><Icon name="info"/><span>Updates to your profile will be synced to Autofill Information for future applications.</span></div>
    <div className="rp-editor-body">
      {section === 'personal' ? <>
        <div className="rp-grid rp-grid--three">{input('First Name', 'first_name', { required: true, placeholder: 'First Name' })}{input('Middle Name', 'middle_name', { placeholder: 'Middle Name' })}{input('Last Name', 'last_name', { required: true, placeholder: 'Last Name' })}</div><hr/>
        {input('Email', 'email', { required: true, type: 'email', placeholder: 'Enter your email address' })}
        <div className="rp-grid rp-grid--three"><ReferenceSelect label="Phone Type" value={profile.phone_type} options={['Mobile', 'Home', 'Work', 'Other']} placeholder="Enter your phone type" onChange={phone_type => update({ phone_type })}/><div className="rp-phone rp-span-two" style={{ '--rp-phone-flag': `url(/flags/${({ '+1': 'us', '+44': 'gb', '+49': 'de', '+61': 'au', '+353': 'ie', '+64': 'nz', '+33': 'fr', '+36': 'hu', '+20': 'eg' })[profile.phone_country_code || '+1']}.png)` }}><ReferenceField label="Phone" required><div><ReferenceSelect label="Phone country" value={profile.phone_country_code || '+1'} options={[{ value: '+1', label: '+1' }, { value: '+44', label: '+44' }, { value: '+49', label: '+49' }, { value: '+61', label: '+61' }, { value: '+353', label: '+353' }, { value: '+64', label: '+64' }, { value: '+33', label: '+33' }, { value: '+36', label: '+36' }, { value: '+20', label: '+20' }]} onChange={phone_country_code => update({ phone_country_code })}/><input aria-label="Phone number" required type="tel" placeholder="Enter your phone number" value={profile.phone || ''} onChange={e => update({ phone: e.target.value })}/></div></ReferenceField></div></div><hr/>
        {input('Address Line', 'address_line', { required: true, placeholder: 'Enter your street address' })}
        <div className="rp-grid rp-grid--three"><ReferenceSelect label="Country/Region" required searchable value={profile.country} placeholder="Select country" options={countries.map(c => c.label)} onChange={country => update({ country, state: '', city: '', postal_code: '' })}/>{input('State/Province', 'state', { required: true, placeholder: 'Enter your current state' })}<ReferenceSelect label="City" required searchable creatable value={profile.city} placeholder="Enter your current city" options={cities} onChange={city => update({ city })}/></div>
        <div className="rp-grid rp-grid--three">{input('County', 'county', { placeholder: 'Enter your current county' })}{input('Postal Code', 'postal_code', { required: true, placeholder: 'Enter postal code for your address' })}</div><hr/>
      </> : null}
      {['personal', 'linkedin'].includes(section) ? <>{input('LinkedIn URL', 'linkedin_url', { required: true, type: 'url', placeholder: 'Enter your LinkedIn url', pattern: 'https?://([a-zA-Z0-9-]+\\.)?linkedin\\.com/in/.+' })}<p className="rp-linkedin-hint">Update saves your LinkedIn URL. Sync your private connections with the Runr extension. <button type="button" disabled={refreshing} onClick={onRefresh}>{refreshing ? 'Syncing…' : 'Sync connections'}</button></p>{section === 'personal' ? <>{input('GitHub URL', 'github_url', { type: 'url', placeholder: 'Enter your GitHub url' })}{input('Portfolio URL', 'website', { type: 'url', placeholder: 'Enter your Portfolio url' })}</> : null}</> : null}
      {section === 'education' ? records('education', 'Education') : null}
      {section === 'experience' ? records('recent_experience', 'Work Experience') : null}
      {section === 'skills' ? <ReferenceSkills values={list(profile.competencies)} onChange={competencies => update({ competencies })}/> : null}
      {section === 'employment' ? <><div className="rp-employment-card rp-work-authorization"><ReferenceField label="Countries where you want to work?" required><div className="rp-work-countries" role="group" aria-label="Countries where you want to work">{workCountries.map(country => <button key={country} type="button" aria-label={country} title={country} aria-pressed={list(profile.application_details?.work_countries).includes(country)} onClick={() => { const current = list(profile.application_details?.work_countries); answer('work_countries', current.includes(country) ? current.filter(old => old !== country) : [...current, country]); }}><img src={`/flags/${countryFlags[country]}.png`} alt=""/></button>)}</div></ReferenceField>{list(profile.application_details?.work_countries).map(country => { const auth = countryAuthorization(profile.application_details, country), place = `${['United States', 'United Kingdom'].includes(country) ? 'the ' : ''}${country}`; return <section className="rp-country-auth" key={country} aria-label={`${country} work authorization`}><h3><img src={`/flags/${countryFlags[country]}.png`} alt=""/>{country}</h3>{[['citizen', `Are you a citizen of ${place}?`], ...(auth.citizen === 'No' ? [['authorized', `Are you legally authorized to work in ${place}?`], ['requires_sponsorship', `Will you now or in the future require employer sponsorship in ${place}?`]] : [])].map(([key, label]) => <fieldset className="rp-radio-row" key={key}><legend>{label}</legend>{yesNo.map(value => <label key={value}><input type="radio" name={`${country}-${key}`} value={value} checked={auth[key] === value} onChange={() => authorize(country, key, value)}/><span>{value}</span></label>)}</fieldset>)}{auth.citizen === 'No' ? <ReferenceSelect label="Authorization basis" disabled={auth.authorized === 'No'} value={auth.basis || ''} options={authorizationBases} onChange={value => authorize(country, 'basis', value)}/> : null}</section>; })}</div>
        {referenceQuestions.map(([key, label, options]) => <div className="rp-employment-card" key={key}><ReferenceSelect label={label} required={key !== 'pronouns'} multiple={key === 'sexual_orientation'} value={profile.application_details?.[key] || (key === 'sexual_orientation' ? [] : '')} options={options} onChange={value => answer(key, value)}/></div>)}
      </> : null}
      {error ? <p className="rp-save-error" role="alert">{error}</p> : null}
    </div>
  </form>;
}
