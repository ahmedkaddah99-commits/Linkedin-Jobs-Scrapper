import { useEffect, useState } from 'react';
import { useSession } from '../../context/SessionContext';
import { buildPersonalizedJobsQuery, hasSelectedJobFunction } from '../../lib/personalizedJobsApi';

export default function FilterJobCount({ filters, enabled = true, request: providedRequest }) {
  const { request: sessionRequest } = useSession();
  const request = providedRequest || sessionRequest;
  const eligible = enabled && (hasSelectedJobFunction(filters) || Boolean(filters.companyId));
  const query = buildPersonalizedJobsQuery(filters, { limit: 1, view: 'cards' }).toString();
  const [result, setResult] = useState(null);
  useEffect(() => {
    if (!eligible) return undefined;
    let active = true;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const payload = await request(`/personalized-jobs?${query}`, { signal: controller.signal, timeoutMs: 15000 });
        if (active) setResult({ query, count: Number.isInteger(payload?.total) ? payload.total : null });
      } catch {
        if (active) setResult({ query, count: null });
      }
    }, 350);
    return () => { active = false; clearTimeout(timer); controller.abort(); };
  }, [eligible, query, request]);
  if (!enabled) return null;
  if (!eligible) return <span className="runr-filter-count" role="status">Choose a Job Function</span>;
  const current = result?.query === query;
  return <span className="runr-filter-count" role="status">{!current ? 'Checking jobs…' : result.count == null ? 'Count unavailable' : `${result.count.toLocaleString()} jobs`}</span>;
}
