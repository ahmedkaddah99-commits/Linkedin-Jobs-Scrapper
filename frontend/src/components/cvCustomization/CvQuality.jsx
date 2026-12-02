import { useEffect, useRef, useState } from 'react';
import { SECTION_LABELS } from '../../lib/cvCustomization.js';

export function issueValue(cv, anchor) {
  if (anchor.section === 'contact' || anchor.section === 'summary') return cv[anchor.field] || '';
  const entry = cv[anchor.section]?.[anchor.entry];
  return anchor.bullet != null ? entry?.bullets?.[anchor.bullet] || '' : anchor.field === 'bullets' ? '' : entry?.[anchor.field] || '';
}
export function applyIssue(cv, anchor, text) {
  const next = structuredClone(cv);
  if (anchor.section === 'contact' || anchor.section === 'summary') next[anchor.field] = text;
  else if (anchor.bullet != null) next[anchor.section][anchor.entry].bullets[anchor.bullet] = text;
  else if (anchor.field === 'bullets') next[anchor.section][anchor.entry].bullets = [text];
  else next[anchor.section][anchor.entry][anchor.field] = text;
  return next;
}

export default function CvQuality({ cv, source, request, assetId, revision, sample, onChange, savedAnalysis, onReport }) {
  const [report, setReport] = useState(null), [busy, setBusy] = useState(false), [error, setError] = useState('');
  const [selected, setSelected] = useState(null), [replacement, setReplacement] = useState(''), [evidence, setEvidence] = useState('');
  const [suggestion, setSuggestion] = useState(null), [proposing, setProposing] = useState(false), [filter, setFilter] = useState('all');
  const [retry, setRetry] = useState(0);
  const initial = useRef(null), sequence = useRef(0);
  const repairPane = useRef(null);
  useEffect(() => {
    if (selected) { repairPane.current?.scrollIntoView({ block: 'nearest' }); repairPane.current?.focus({ preventScroll: true }); }
  }, [selected]);
  const serialized = JSON.stringify(cv);
  useEffect(() => {
    const token = ++sequence.current;
    setBusy(true); setError(''); setSelected(null); setSuggestion(null);
    if (sample) { setBusy(false); return; }
    if (savedAnalysis?.serialized === serialized) {
      setReport(savedAnalysis.report); initial.current = savedAnalysis.report; setBusy(false); return;
    }
    const timer = setTimeout(async () => {
      try {
        const result = await request('/cv-customization/quality', { method: 'POST', body: { asset_id: assetId, revision, cv: JSON.parse(serialized) } });
        if (sequence.current !== token) return;
        if (!result.quality) throw new Error('CV quality analysis is unavailable. Retry to check this document.');
        if (!initial.current) initial.current = result.quality;
        setReport(result.quality);
      } catch (e) { if (sequence.current === token) setError(e.message); }
      finally { if (sequence.current === token) setBusy(false); }
    }, 350);
    return () => { clearTimeout(timer); sequence.current++; };
  }, [serialized, assetId, revision, request, sample, retry, savedAnalysis]);

  async function propose() {
    const token = sequence.current;
    setProposing(true); setError('');
    try {
      const result = await request('/cv-customization/repair', { method: 'POST', body: { asset_id: assetId, revision, cv, issue_id: selected.id, issue: selected, evidence }, timeoutMs: 120000 });
      if (token !== sequence.current) return;
      if (!result.suggestion?.after) throw new Error('No suggestion was returned. You can edit the wording yourself.');
      setSuggestion(result.suggestion); setReplacement(result.suggestion.after);
    } catch (e) { if (token === sequence.current) setError(e.message); }
    finally { setProposing(false); }
  }
  function choose(issue) { setSelected(issue); setReplacement(issueValue(cv, issue.anchor)); setEvidence(''); setSuggestion(null); setError(''); }
  async function analyzeInDepth() {
    const token = sequence.current;
    setProposing(true); setError(''); setSelected(null);
    try {
      const result = await request('/cv-customization/quality-ai', { method: 'POST', body: { asset_id: assetId, revision, cv }, timeoutMs: 120000 });
      if (token !== sequence.current) return;
      if (!result.quality) throw new Error('The in-depth analysis was not returned. Retry to continue.');
      initial.current = result.quality; setReport(result.quality); onReport?.({ serialized, report: result.quality });
    } catch (e) { if (token === sequence.current) setError(e.message); }
    finally { setProposing(false); }
  }
  const groups = report ? [...new Set(report.issues.map(i => i.anchor.section))] : [];
  const filtered = report?.issues.filter(i => filter === 'all' || i.severity === filter) || [];
  const fixed = initial.current?.issues.filter(i => !report?.issues.some(current => current.id === i.id)).length || 0;
  return <section className="cv-quality" aria-label="CV quality report">
    <header><div><p className="cv-eyebrow">Resume analysis report</p><h3>Make every section stronger</h3><p>Writing quality is separate from your job-match percentage and CV alignment.</p></div><strong className="cv-quality-grade" aria-label={`Quality grade ${report?.grade || 'pending'}`}>{report?.grade || '—'}</strong></header>
    {sample ? <p>This sample demonstrates tailoring. Select your uploaded CV for a quality report and individual repairs.</p> : null}
    {busy ? <p role="status">Checking the current CV…</p> : report ? <><div className="cv-quality-counts">{['urgent', 'critical', 'optional'].map(s => <button type="button" className={`cv-severity-${s}`} aria-pressed={filter === s} onClick={() => setFilter(filter === s ? 'all' : s)} key={s}><strong>{report.counts[s]}</strong>{s} fixes</button>)}</div><p>{report.summary}</p><small>{report.method === 'ai-and-rules' || report.method === 'saved-review' ? 'AI review and completeness checks' : 'Rule-based quality grade'} · Checked {new Date(report.analyzed_at).toLocaleString()} · {fixed} original issues no longer flagged</small><nav className="cv-quality-sections" aria-label="Section issue counts">{groups.map(g => <a key={g} href={`#quality-${g}`}>{SECTION_LABELS[g] || 'Contact details'} ({report.issues.filter(i => i.anchor.section === g).length})</a>)}</nav></> : null}
    {error ? <p className="cv-error" role="alert">{error}</p> : null}
    {savedAnalysis && savedAnalysis.serialized !== serialized ? <p role="status">Your CV changed. Analyze it in depth again to refresh the AI writing suggestions. Completeness checks below use the current text.</p> : null}
    {!sample ? <div className="cv-workspace-tabs"><button className="cv-primary" type="button" disabled={busy || proposing} onClick={analyzeInDepth}>{proposing ? 'Working on your CV…' : 'Analyze CV in depth'}</button><button className="cv-link" type="button" disabled={busy || proposing} onClick={() => { onReport?.(null); setRetry(n => n + 1); }}>Recheck CV quality</button></div> : null}
    {!busy && report ? <div className="cv-quality-layout"><div>{groups.map(g => <section id={`quality-${g}`} key={g}><h4>{SECTION_LABELS[g] || 'Contact details'}</h4>{filtered.filter(i => i.anchor.section === g).map(issue => <article className="cv-quality-issue" key={issue.id}><span className={`cv-severity-${issue.severity}`}>{issue.severity} · {issue.category}</span><h5>{issue.title}</h5>{issue.anchor.entry != null ? <small>{cv[g][issue.anchor.entry]?.company || cv[g][issue.anchor.entry]?.title} {issue.anchor.bullet != null ? `· Bullet ${issue.anchor.bullet + 1}` : ''}</small> : null}{issue.text ? <blockquote>{issue.text}</blockquote> : null}<p>{issue.reason}</p><button type="button" className="cv-secondary" onClick={() => choose(issue)}>Fix: {issue.title}</button></article>)}</section>)}{!filtered.length ? <p>No issues in this view. Review the content and export preview before applying.</p> : null}</div>
      {selected ? <aside ref={repairPane} tabIndex={-1} className="cv-repair" aria-label="Review CV repair"><h4>{selected.title}</h4><p>{selected.reason}</p><strong>Original</strong><blockquote>{issueValue(cv, selected.anchor) || 'Not provided'}</blockquote><label>Additional facts you can confirm<textarea value={evidence} onChange={e => setEvidence(e.target.value)} placeholder="Optional: a verified result, scope or example" /></label>{selected.text && !['name', 'email', 'title', 'period', 'bullets'].includes(selected.anchor.field) ? <button type="button" className="cv-secondary" disabled={proposing} onClick={propose}>{proposing ? 'Preparing suggestion…' : 'Suggest better wording'}</button> : <p>Add the correct detail yourself. AI cannot know missing dates or contact information.</p>}<label>Proposed wording<textarea aria-label="Proposed wording" value={replacement} onChange={e => setReplacement(e.target.value)} /></label>{suggestion ? <p>{suggestion.explanation}</p> : null}<p className="cv-footnote">Confirm that every claim is accurate before accepting.</p><div className="cv-repair-actions"><button type="button" className="cv-primary" disabled={proposing || !replacement.trim()} onClick={() => { onChange(applyIssue(cv, selected.anchor, replacement.trim())); setSelected(null); }}>Accept repair</button><button type="button" className="cv-secondary" onClick={() => { setSelected(null); setSuggestion(null); }}>Reject / close</button></div>{source ? <small>Your original uploaded CV stays unchanged.</small> : null}</aside> : null}</div> : null}
  </section>;
}
