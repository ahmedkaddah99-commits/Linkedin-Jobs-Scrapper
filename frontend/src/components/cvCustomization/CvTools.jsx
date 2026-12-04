import { useState } from 'react';
import { requirementsForJob } from '../../lib/cvCustomization.js';
import './cvCustomization.css';

export function CvTools({ onCustomize, onAnalyze, onLetter, hasLetter = false }) {
  const [customized, setCustomized] = useState(false);
  return <aside className="cv-tools-rail" aria-label="AI Tools"><h2>AI Tools</h2>{[
    {title:'Customize Your Resume',subtitle:'Maximize your interview chances',icon:'auto_awesome',action:() => { setCustomized(true); onCustomize(); },primary:true},
    {title:hasLetter ? 'View Cover Letter' : 'Build Cover Letter',subtitle:'Make your application stand out',icon:'mail',action:onLetter},
    {title:'Analyze How Well You Fit',subtitle:'Understand your strength & weakness',icon:'thumb_up',action:onAnalyze},
  ].map(tool => <button key={tool.icon} type="button" className={tool.primary && !customized ? 'cv-tool-primary cv-tool-glow' : ''} onClick={tool.action}><span className="cv-tool-top"><span aria-hidden="true" className="material-symbols-outlined">{tool.icon}</span><span aria-hidden="true">{String.fromCharCode(8250)}</span></span><span className="cv-tool-copy"><strong>{tool.title}</strong><small>{tool.subtitle}</small></span></button>)}</aside>;
}
export function QualificationTags({ job, confirmations, onChange }) {
  const terms = requirementsForJob(job).keywords;
  if (!terms.length) return null;
  return <div className="cv-job-qualifications"><span className="job-skill-legend"><i aria-hidden="true" />Represents the skills you have</span><p>Find out how your skills align with this job's requirements. If anything seems off, you can easily click on the tags to select or unselect skills to reflect your actual expertise.</p><div className="cv-chips">{terms.map(term => <button type="button" key={term.label} aria-pressed={Boolean(confirmations[term.label]?.confirmed)} title={term.source} onClick={() => onChange({ ...confirmations, [term.label]: { ...confirmations[term.label], confirmed: !confirmations[term.label]?.confirmed } })}>{term.label}</button>)}</div></div>;
}
