import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { SECTION_LABELS } from '../../lib/cvCustomization.js';
import CvDocument from './CvDocument.jsx';

export function issueValue(cv, anchor) {
  if(anchor.section==='contact' || anchor.section==='summary')return cv[anchor.field] || '';
  const entry=cv[anchor.section]?.[anchor.entry];
  return anchor.bullet!=null ? entry?.bullets?.[anchor.bullet] || '' : anchor.field==='bullets' ? '' : entry?.[anchor.field] || '';
}
export function applyIssue(cv,anchor,text) {
  const next=structuredClone(cv);
  if(anchor.section==='contact' || anchor.section==='summary')next[anchor.field]=text;
  else if(anchor.bullet!=null)next[anchor.section][anchor.entry].bullets[anchor.bullet]=text;
  else if(anchor.field==='bullets')next[anchor.section][anchor.entry].bullets=[text];
  else next[anchor.section][anchor.entry][anchor.field]=text;
  return next;
}
export default function CvQuality({cv,request,assetId,revision,onChange,savedAnalysis,onReport,style={font:'sans',accent:'#111111'}}) {
  const [report,setReport]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const [selected,setSelected]=useState(null),[replacement,setReplacement]=useState(''),[suggestion,setSuggestion]=useState(null),[proposing,setProposing]=useState(false),[fullReport,setFullReport]=useState(false);
  const proposalSequence=useRef(0), sequence=useRef(0), drawer=useRef(null), serialized=JSON.stringify(cv);
  useEffect(()=>{
    const token=++sequence.current;setBusy(true);
    if(savedAnalysis?.serialized===serialized){setReport(savedAnalysis.report);setBusy(false);return;}
    const timer=setTimeout(async()=>{
      try{const result=await request('/cv-customization/quality',{method:'POST',body:{asset_id:assetId,revision,cv:JSON.parse(serialized)}});if(token===sequence.current)setReport(result.quality);}
      catch(e){if(token===sequence.current)setError(e.message);}finally{if(token===sequence.current)setBusy(false);}
    },300);
    return ()=>{clearTimeout(timer);sequence.current++;};
  },[serialized,assetId,revision,request,savedAnalysis]);
  useEffect(()=>{
    if(!selected && !fullReport)return;
    const previous=document.activeElement,overflow=document.body.style.overflow;
    document.body.style.overflow='hidden';drawer.current?.querySelector('button')?.focus();
    const keyboard=e=>{
      if(e.key==='Escape'){setSelected(null);setFullReport(false);}
      if(e.key!=='Tab')return;
      const nodes=[...drawer.current.querySelectorAll('button:not(:disabled),textarea,[tabindex="0"]')].filter(n=>n.getClientRects().length),first=nodes[0],last=nodes.at(-1);
      if(e.shiftKey && document.activeElement===first){e.preventDefault();last?.focus();}else if(!e.shiftKey && document.activeElement===last){e.preventDefault();first?.focus();}
    };
    document.addEventListener('keydown',keyboard);
    return ()=>{document.body.style.overflow=overflow;document.removeEventListener('keydown',keyboard);previous?.focus();};
  },[!!selected,fullReport]);
  async function propose(issue=selected) {
    const token=sequence.current, proposal=++proposalSequence.current;setProposing(true);setError('');
    try{const result=await request('/cv-customization/repair',{method:'POST',body:{asset_id:assetId,revision,cv,issue_id:issue.id,issue},timeoutMs:120000});if(token===sequence.current && proposal===proposalSequence.current){setSuggestion(result.suggestion);setReplacement(result.suggestion?.after || issueValue(cv,issue.anchor));}}
    catch(e){if(token===sequence.current && proposal===proposalSequence.current)setError(e.message);}finally{if(proposal===proposalSequence.current)setProposing(false);}
  }
  function choose(issue){setSelected(issue);setReplacement(issueValue(cv,issue.anchor));setSuggestion(null);setError('');if(issue.text && !['name','email','title','period','bullets'].includes(issue.anchor.field))propose(issue);}
  async function analyze(){const token=sequence.current;setBusy(true);setError('');try{const result=await request('/cv-customization/quality-ai',{method:'POST',body:{asset_id:assetId,revision,cv},timeoutMs:120000});if(token===sequence.current){setReport(result.quality);onReport?.({serialized,report:result.quality});}}catch(e){if(token===sequence.current)setError(e.message);}finally{setBusy(false);}}
  const issues=report?.issues || [],counts=report?.counts || {}, group=selected ? issues.filter(i=>i.anchor.section===selected.anchor.section && i.anchor.entry===selected.anchor.entry) : [];
  return <section className="cv-quality" aria-label="CV quality report"><header className="cv-quality-summary"><strong className="cv-quality-grade" aria-label={`Quality grade ${report?.grade || 'pending'}`}>{report?.grade || '—'}</strong><span className="cv-grade-label">{report?.grade==='A' ? 'EXCELLENT' : report?.grade==='B' ? 'GOOD' : 'NEEDS WORK'}</span><button type="button" className="cv-report-link" onClick={()=>setFullReport(true)}>View Full Report ›</button><div className="cv-quality-counts">{['urgent','critical','optional'].map(s=><button type="button" className={`cv-severity-${s}`} key={s} onClick={()=>{const issue=issues.find(i=>i.severity===s);if(issue)choose(issue);}}><strong>{counts[s] ?? '—'}</strong>{s.toUpperCase()} FIX</button>)}</div><button type="button" className="cv-reanalyze" disabled={busy || proposing} onClick={analyze}>{busy ? 'Analyzing...' : 'Re-Analyze'}</button></header>
    {error && !selected && <p className="cv-error" role="alert">{error}</p>}
    <CvDocument cv={cv} onChange={onChange} style={style} qualityReport={report} onFix={choose}/>
    {(selected || fullReport) && createPortal(<div className="cv-fix-overlay" onMouseDown={e=>{if(e.target===e.currentTarget){setSelected(null);setFullReport(false);}}}><section ref={drawer} className="cv-fix-drawer" role="dialog" aria-modal="true" aria-label={fullReport ? 'Resume Analysis Report' : 'Review CV repair'}><header><button type="button" className="cv-close" aria-label="Close drawer" onClick={()=>{setSelected(null);setFullReport(false);}}>›</button><h2>{fullReport ? 'Resume Analysis Report' : SECTION_LABELS[selected.anchor.section] || 'Contact Details'}</h2>{selected && <span className={`cv-fix-count cv-severity-${selected.severity}`}>{group.length} {selected.severity}</span>}</header>
      {fullReport ? <div className="cv-full-report"><div className="cv-full-report-grade"><strong className="cv-quality-grade">{report?.grade || '—'}</strong><h3>Analysis Summary</h3></div>{['Relevance','Impact','Brevity','Clarity'].map(category=>{const found=issues.filter(i=>i.category===category);return found.length ? <section key={category}><h3>{category}</h3>{found.slice(0,4).map(i=><button type="button" key={i.id} onClick={()=>{setFullReport(false);choose(i);}}><strong>{i.title}</strong><p>{i.reason}</p></button>)}</section>:null;})}<button type="button" className="cv-primary" onClick={()=>setFullReport(false)}>Begin Improvements Now</button></div>
      : <div className="cv-fix-layout"><nav aria-label="Section issues">{group.map((i,index)=><button type="button" key={i.id} aria-current={i.id===selected.id ? 'page':undefined} onClick={()=>choose(i)}><span className={`cv-issue-dot cv-severity-${i.severity}`}/>{i.anchor.bullet==null ? 'Overall' : `Bullet ${i.anchor.bullet+1}`} {group.filter(g=>g.anchor.bullet===i.anchor.bullet).length>1 ? `· ${index+1}` : ''}</button>)}</nav><div className="cv-fix-timeline"><article><span className="cv-timeline-icon">▤</span><h3>Original</h3><p>{issueValue(cv,selected.anchor) || 'Not provided'}</p></article><article><span className="cv-timeline-icon cv-icon-issue">☹</span><h3>Check Your Issues</h3><strong>{selected.title}</strong><div className="cv-issue-explanation"><h4>Issue Detected</h4><p>{selected.reason}</p></div></article><article><span className="cv-timeline-icon">✧</span><h3>View AI-generated Version</h3>{proposing ? <p role="status">Writing your new version...</p> : suggestion ? <p><del>{suggestion.before}</del><ins>{suggestion.after}</ins></p> : <p>{error || 'Edit your version below.'}</p>}</article><article><span className="cv-timeline-icon">▤</span><h3>Write Your New Version</h3><textarea aria-label="Proposed wording" value={replacement} onChange={e=>setReplacement(e.target.value)}/><div className="cv-repair-actions"><button type="button" className="cv-secondary" disabled={proposing || !selected.text} onClick={()=>propose()}>Write with AI</button><button type="button" className="cv-primary" disabled={proposing || !replacement.trim()} onClick={()=>{onChange(applyIssue(cv,selected.anchor,replacement.trim()));setSelected(null);}}>Submit New Version</button></div>{error && <p role="alert">{error}</p>}</article></div></div>}
    </section></div>,document.body)}
  </section>;
}
