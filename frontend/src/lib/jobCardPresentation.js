const missing = value => !value || /^(unknown|not specified|not provided|null|none)$/i.test(String(value).trim());

export function workModelLabel(value) {
  const text = String(value || '').toLowerCase().replace(/[\s-]+/g, '_');
  if (/hybrid/.test(text)) return 'Hybrid';
  if (/remote|work_from_home/.test(text)) return 'Remote';
  if (/onsite|on_site|in_person|office/.test(text)) return 'Onsite';
  return '';
}

export function jobLocations(value) {
  if (missing(value)) return [];
  let locations = value;
  if (typeof value === 'string') {
    try { locations = JSON.parse(value); } catch { locations = value.split(/\s*[;|]\s*/); }
  }
  if (!Array.isArray(locations)) locations = [locations];
  return [...new Set(locations.flatMap(item => {
    if (item && typeof item === 'object') return [item.city, item.region || item.state, item.country].filter(v => !missing(v)).join(', ');
    return String(item || '').split(',').map(s => s.trim().replace(/^\d{4,6}\s+/, '').replace(/\s+Corporate$/i, '')).filter(s => !missing(s) && !/^\d+$/.test(s) && !/(?:straße|strasse|street|road|avenue|boulevard|platz|rue|allee|weg)\b|\b(?:way|drive|lane)\b/i.test(s) && !/^\d+\s+\S/.test(s)).filter((s, i, all) => all.indexOf(s) === i).join(', ');
  }).filter(Boolean))];
}

export function salaryText(job) {
  const salary = job.salary || job.structuredDescription?.salary?.value;
  if (!salary || typeof salary !== 'object' || !salary.currency || !salary.period) return '';
  const period = ({year:'year',yearly:'year',annual:'year',annually:'year',per_year:'year',month:'month',monthly:'month',per_month:'month',week:'week',weekly:'week',hour:'hour',hourly:'hour',day:'day',daily:'day'})[String(salary.period).toLowerCase()];
  if (!period) return '';
  const min = salary.min ?? salary.minimum, max = salary.max ?? salary.maximum;
  if (typeof min === 'number' && typeof max === 'number' && min > max) return '';
  const amounts = [min, max].filter(v => typeof v === 'number' && Number.isFinite(v) && v >= 0);
  if (!amounts.length) return '';
  const format = value => new Intl.NumberFormat('en-US', { style: 'currency', currency: salary.currency, maximumFractionDigits: 0 }).format(value);
  try {
    const range = amounts.length === 2 && min !== max ? `${format(min)}–${format(max)}` : `${min == null ? 'Up to ' : max == null ? 'From ' : ''}${format(amounts[0])}`;
    return `${range}/${period}${salary.is_ote === true || salary.compensation_type === 'ote' ? ' OTE' : ''}`;
  } catch { return ''; }
}

export function matchCoverage(match = {}) {
  const measured = Object.values(match.dimensions || {}).filter(d => typeof d?.score === 'number' && Number.isFinite(d.score)).length;
  const coverage = typeof match.coverage === 'number' ? Math.max(0, Math.min(3, match.coverage)) : measured;
  return match.state === 'partial' ? `${coverage}/3 dimensions assessed` : '';
}

export function companySummary(job) {
  const profile = job.companyProfile || {};
  const value = profile.fields?.description?.value || profile.description || profile.fields?.industry?.value;
  return typeof value === 'string' && !missing(value) ? value : '';
}

export function missingMatchExplanation(key, dimension = {}) {
  if (dimension.score != null) return null;
  if (key === 'skill') return {text:'The posting does not yet have established skill requirements. Editing your profile cannot fill this employer-data gap.'};
  if (key === 'experience_level' && dimension.required_years == null && !dimension.required_levels?.length) return {text:'The posting does not establish an experience or seniority requirement yet.'};
  if (key === 'industry_experience' && !dimension.mappings?.length) return {text:'The employer’s industry requirements have not been established yet.'};
  return key === 'industry_experience'
    ? {text:'Your saved work history needs explicit industry context to assess this dimension.',href:'/profile#profile-experience',action:'Review work experience'}
    : {text:'Relevant experience is not established from your saved work history. Review role descriptions and dates.',href:'/profile#profile-experience',action:'Review experience and dates'};
}

// Remove only a corroborated employer-site suffix; retain the original in the view model.
export function cleanJobTitle(title, company) {
  const value=String(title || '').trim(), employer=String(company || '').trim();
  const match=value.match(/^(.*?)\s+Job Details\s*\|\s*(.+)$/i);
  return match && match[1].trim() && employer && match[2].trim().toLocaleLowerCase()===employer.toLocaleLowerCase() ? match[1].trim() : value;
}
