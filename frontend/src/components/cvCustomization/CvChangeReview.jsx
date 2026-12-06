export default function CvChangeReview({ source, cv, onChange }) {
  const changes = [];
  function compare(before, after, path = []) {
    if (before === undefined || after === undefined) {
      if (before !== after) changes.push({ before, after, path });
    } else if (typeof before === 'string' && typeof after === 'string') {
      if (before !== after) changes.push({ before, after, path });
    } else if (before && after && typeof before === 'object' && typeof after === 'object') {
      new Set([...Object.keys(before), ...Object.keys(after)]).forEach(key => { if (!['order','text_formats'].includes(key)) compare(before[key], after[key], [...path, key]); });
    }
  }
  compare(source, cv);
  const wording = value => typeof value === 'string' ? value : value === undefined ? '' : JSON.stringify(value);
  function reject(change) {
    const next = structuredClone(cv); let parent = next;
    for (const key of change.path.slice(0, -1)) parent = parent[key];
    const key = change.path.at(-1);
    if (Array.isArray(parent) && change.before === undefined) parent.splice(Number(key), 1);
    else if (Array.isArray(parent) && change.after === undefined) parent.splice(Number(key), 0, structuredClone(change.before));
    else if (change.before === undefined) delete parent[key];
    else parent[key] = structuredClone(change.before);
    onChange(next);
  }
  return <section className="cv-individual-changes" aria-label="Review individual changes"><h4>Review individual wording changes</h4><p>Keep a change by leaving it in place, or reject it to restore the baseline wording. Undo edit reverses your last action.</p>{changes.map(change => <article key={change.path.join('.')}><strong>{change.path.map(v => /^\d+$/.test(v) ? Number(v) + 1 : v).join(' · ')}</strong><p><del>{wording(change.before) || 'Not provided'}</del></p><p><ins>{wording(change.after) || 'Removed'}</ins></p><button type="button" className="cv-secondary" onClick={() => reject(change)}>Reject this change</button></article>)}{!changes.length ? <p>No wording differences to review.</p> : null}</section>;
}
