export default function CvChangeReview({ source, cv, onChange }) {
  const changes = [];
  function compare(before, after, path = []) {
    if (typeof before === 'string' && typeof after === 'string') {
      if (before !== after) changes.push({ before, after, path });
    } else if (before && after && typeof before === 'object' && typeof after === 'object') {
      Object.keys(before).forEach(key => { if (key !== 'order' && Object.hasOwn(after, key)) compare(before[key], after[key], [...path, key]); });
    }
  }
  compare(source, cv);
  return <section className="cv-individual-changes" aria-label="Review individual changes"><h4>Review individual wording changes</h4><p>Keep a change by leaving it in place, or reject it to restore the baseline wording. Undo edit reverses your last action.</p>{changes.map(change => <article key={change.path.join('.')}><strong>{change.path.map(v => /^\d+$/.test(v) ? Number(v) + 1 : v).join(' · ')}</strong><p><del>{change.before || 'Not provided'}</del></p><p><ins>{change.after || 'Removed'}</ins></p><button type="button" className="cv-secondary" onClick={() => { const next = structuredClone(cv); let parent = next; for (const key of change.path.slice(0, -1)) parent = parent[key]; parent[change.path.at(-1)] = change.before; onChange(next); }}>Reject this change</button></article>)}{!changes.length ? <p>No wording differences to review.</p> : null}</section>;
}
