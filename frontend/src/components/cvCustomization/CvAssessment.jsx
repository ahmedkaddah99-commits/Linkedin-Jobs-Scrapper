import { useId, useLayoutEffect, useRef, useState } from 'react';
import { cvText, termsIn } from '../../lib/cvCustomization.js';
import CvIcon from './CvIcon.jsx';

export function Help({ label, children }) {
  const [open, setOpen] = useState(false), id = useId(), trigger = useRef(null), tip = useRef(null);
  useLayoutEffect(() => {
    if (!open) return;
    const node = tip.current;
    // The top layer escapes the drawer's scroll clipping and stacking contexts.
    node.showPopover();
    function position() {
      const box = trigger.current.getBoundingClientRect(), bounds = node.getBoundingClientRect();
      const left = Math.max(8, Math.min(box.x + box.width / 2 - bounds.width / 2, innerWidth - bounds.width - 8));
      const below = box.bottom + 10 + bounds.height <= innerHeight - 8;
      node.style.left = `${left}px`;
      node.style.top = `${Math.max(8, below ? box.bottom + 10 : box.top - bounds.height - 10)}px`;
      node.dataset.placement = below ? 'bottom' : 'top';
      node.style.setProperty('--cv-tooltip-arrow', `${Math.max(12, Math.min(bounds.width - 12, box.x + box.width / 2 - left))}px`);
    }
    function dismiss(event) {
      if (event.type === 'keydown') {
        if (event.key !== 'Escape') return;
        event.preventDefault(); event.stopImmediatePropagation();
      } else if (trigger.current.contains(event.target) || node.contains(event.target)) return;
      setOpen(false);
    }
    position();
    window.addEventListener('resize', position);
    document.addEventListener('scroll', position, true);
    document.addEventListener('pointerdown', dismiss, true);
    document.addEventListener('keydown', dismiss, true);
    return () => {
      if (node.matches(':popover-open')) node.hidePopover();
      window.removeEventListener('resize', position);
      document.removeEventListener('scroll', position, true);
      document.removeEventListener('pointerdown', dismiss, true);
      document.removeEventListener('keydown', dismiss, true);
    };
  }, [open]);
  return <span className="cv-help" onMouseEnter={() => setOpen(true)} onMouseLeave={() => setOpen(false)}><button ref={trigger} type="button" aria-label={`${label} help`} aria-expanded={open} aria-describedby={open ? id : undefined} onFocus={() => setOpen(true)} onClick={() => setOpen(true)} onBlur={() => setOpen(false)}><CvIcon name="help" size={12}/></button>{open && <span ref={tip} id={id} role="tooltip" popover="manual">{children}</span>}</span>;
}
export function Score({ assessment }) {
  const id = useId().replaceAll(':', '');
  const score = assessment?.score, angle = Math.PI * (1 - (score || 0) / 10);
  return <div className="cv-match-gauge" aria-label={`CV alignment ${score == null ? 'not assessed' : score.toFixed(1)} out of 10`}><svg viewBox="0 0 220 124" aria-hidden="true"><defs><linearGradient id={id}><stop stopColor="#ff414e"/><stop offset=".3" stopColor="#ffae32"/><stop offset=".5" stopColor="#f3e253"/><stop offset=".7" stopColor="#6bd0df"/><stop offset="1" stopColor="#00d69b"/></linearGradient></defs><path d="M 12 112 A 98 98 0 0 1 208 112" fill="none" stroke={`url(#${id})`} strokeWidth="16" strokeLinecap="round"/><circle cx={110 + 98 * Math.cos(angle)} cy={112 - 98 * Math.sin(angle)} r="10" fill="white" stroke="#151515" strokeWidth="3"/></svg><strong>{score == null ? '—' : score.toFixed(1)}</strong><small>{score == null ? 'Not assessed' : score >= 8 ? 'Excellent' : score >= 6 ? 'Good' : 'Poor'} <Help label="CV alignment">Comparison of your CV with this job’s requirements.</Help></small></div>;
}
export default function CvAssessment({ cv, job, assessment, selector, resumeLabel }) {
  const status = d => <span aria-label={d.status} className={`cv-status cv-status--${d.status}`}><CvIcon name={d.status === 'matched' ? 'check' : d.status === 'partial' ? 'warning' : d.status === 'unknown' ? 'minus' : 'close'}/></span>;
  return <section className="cv-assessment"><header><h3>{assessment.score == null ? 'Compare Your Resume With This Job' : `Your Resume is a ${assessment.score >= 8 ? 'Strong' : assessment.score >= 6 ? 'Good' : 'Low'} Match for This Job`}</h3><Score assessment={assessment}/></header>
    <div className="cv-comparison-head"><span>Overview</span><div><span className="cv-company-icon">{(job.company || 'J').slice(0, 1)}</span><div><small>{job.company}</small><strong>{job.title || 'Selected job'}</strong></div></div><div><span className="material-symbols-outlined">description</span><div><small>Your resume</small><strong>{resumeLabel || cv.name || 'Your resume'}</strong></div>{selector}</div></div>
    {assessment.dimensions.map(d => <div className={`cv-comparison-row cv-row-${d.key}`} key={d.key}><div className="cv-dimension"><span>{{title:'Job Title',years:'Years of Experience',industry:'Industry Experience',keywords:'ATS Job Keywords',summary:'Summary'}[d.key]}{d.key === 'keywords' ? ` (${assessment.keywords.matched.length}/${job.keywords.length})` : ''} <Help label={d.title}>{d.explanation}</Help></span>{status(d)}</div>
      {d.key === 'title' ? <><div>{job.title || 'Not specified'}</div><div>{cv.experience?.slice(0, 2).map(e => e.title).join(' / ') || cv.headline || 'Not provided'}</div></>
        : d.key === 'years' ? <><div>{job.years == null ? 'Not specified' : `${job.years}+ years exp`}</div><div>{assessment.years == null ? 'Dates not provided' : `${assessment.years}+ years exp`}</div></>
          : <div className="cv-dimension-wide">{d.key === 'industry' ? <div className="cv-chips">{(job.industries || []).map(label => <span key={label} className={termsIn(cvText(cv), [{label}]).length ? 'is-matched' : ''}>{label}</span>)}</div>
            : d.key === 'keywords' ? <div className="cv-chips">{job.keywords.map(t => <span key={t.label} className={assessment.keywords.matched.includes(t) ? 'is-matched' : ''}>{assessment.keywords.matched.includes(t) ? '✓ ' : ''}{t.label}</span>)}</div>
              : <p>{cv.summary || 'Add a professional summary.'}</p>}</div>}
    </div>)}
  </section>;
}
