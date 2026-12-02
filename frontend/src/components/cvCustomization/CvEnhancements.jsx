import { useState } from 'react';
import { Help } from './CvAssessment.jsx';

const sections = [['summary','Summary'],['skills','Skills'],['experience','Work Experience'],['projects','Projects']];
export default function CvEnhancements({ assessment, options, onChange }) {
  const [custom, setCustom] = useState({});
  const patch = value => onChange({...options,...value});
  const toggle = (key, value) => patch({[key]: options[key].includes(value) ? options[key].filter(v => v !== value) : [...options[key], value]});
  const groupFor = t => /tool|software|platform/i.test(t.category || '') ? 'Tools' : /soft|interpersonal/i.test(t.category || '') ? 'Soft Skills' : 'Functional Skills';
  const groups = ['Functional Skills','Tools','Soft Skills'];
  const missing = assessment.keywords.missing;
  const added = options.keywords.filter(label => !missing.some(t => t.label === label));
  function add(group) {
    const label = custom[group]?.trim();
    if (!label || options.keywords.includes(label)) return;
    patch({keywords:[...options.keywords,label], confirmations:{...options.confirmations,[label]:{confirmed:true,example:`User-selected skill: ${label}`}}});
    setCustom({...custom,[group]:''});
  }
  return <div className="cv-enhancements"><section><h3>1. Choose sections to enhance</h3>{sections.map(([key,label]) => <div className="cv-enhancement" key={key}><div><label><input type="checkbox" checked={options.sections.includes(key)} disabled={key === 'skills'} onChange={() => toggle('sections',key)}/>{label}</label><Help label={label}>Enhance this section for the selected job.</Help></div>{key === 'experience' && options.sections.includes(key) && <fieldset><legend className="sr-only">Experience editing scope</legend><label><input type="radio" name="cv-scope" checked={options.scope === 'quick'} onChange={() => patch({scope:'quick'})}/>Quick Edit (First 2 key experiences)</label><label><input type="radio" name="cv-scope" checked={options.scope === 'full'} onChange={() => patch({scope:'full'})}/>Full Edit (All experiences with longer processing time)</label></fieldset>}</div>)}</section>
    <section><div className="cv-keywords-heading"><h3>2. Add missing ATS job keywords ({options.keywords.length}/{missing.length + added.length})</h3><button type="button" className="cv-link" onClick={() => patch({keywords:[...missing.map(t => t.label),...added]})}>Select all</button></div><div className="cv-keyword-groups">{groups.map(group => <div key={group}><h4>{group}</h4><div className="cv-keyword-options">{missing.filter(t => groupFor(t) === group).map(t => <label key={t.label}><input type="checkbox" checked={options.keywords.includes(t.label)} onChange={() => toggle('keywords',t.label)}/>{t.label}</label>)}</div><form onSubmit={e => {e.preventDefault();add(group);}}><input aria-label={`Add ${group} keywords`} placeholder="Add Keywords" maxLength={100} value={custom[group] || ''} onChange={e => setCustom({...custom,[group]:e.target.value})}/><button type="submit" aria-label={`Add ${group} keyword`}>+</button></form></div>)}{options.keywords.filter(label => !missing.some(t => t.label === label)).map(label => <button key={label} className="cv-custom-keyword" type="button" onClick={() => toggle('keywords',label)}>{label} ×</button>)}</div></section></div>;
}
