import { educationRecord, list } from './profileEditor.js';

export const referenceSections = [['personal', 'Personal'], ['education', 'Education'], ['experience', 'Work Experience'], ['skills', 'Skills'], ['employment', 'Equal Employment']];
export const sectionAnchor = key => ({ experience: 'work-experience', employment: 'equal-employment' }[key] || key);
export const workCountries = ['United States', 'Canada', 'United Kingdom', 'Australia', 'Ireland', 'New Zealand'];
export const countryFlags = { 'United States': 'us', Canada: 'ca', 'United Kingdom': 'gb', Australia: 'au', Ireland: 'ie', 'New Zealand': 'nz' };
export const yesNo = ['Yes', 'No'];
export const authorizationBases = ['Citizen', 'Permanent resident', 'Work visa', 'Student visa', 'Other', 'Not currently authorized'];
export const referenceQuestions = [
  ['disability', 'Do you have a disability?', ['Yes', 'No', 'Decline to state']],
  ['veteran', 'Are you a veteran?', ['Yes', 'No', 'Decline to state']],
  ['gender', 'What is your gender?', ['Male', 'Female', 'Non-Binary', 'Decline to state']],
  ['lgbtq', 'Do you identify as LGBTQ+?', ['Yes', 'No', 'Decline to state']],
  ['race', 'How would you identify your race?', ['American Indian or Alaskan Native', 'Asian', 'Black or African American', 'Hispanic or Latino', 'White', 'Native Hawaiian or Other Pacific Islander', 'Two or More Races', 'Decline to state']],
  ['hispanic_latino', 'Are you Hispanic or Latino?', ['Yes', 'No', 'Decline to state']],
  ['sexual_orientation', 'How would you describe your sexual orientation? (mark all that apply)', ['Asexual', 'Bisexual', 'Gay', 'Heterosexual', 'Lesbian', 'Pansexual', 'Queer', 'I prefer to self-describe', 'Decline to state']],
  ['pronouns', 'What Are Your Pronouns?', ['He/Him', 'She/Her', 'They/Them', 'Other', 'Prefer not to say']],
];

export function personalDraft(profile = {}) {
  const parts = String(profile.name || '').trim().split(/\s+/).filter(Boolean);
  return { ...profile, first_name: profile.first_name ?? parts[0] ?? '', middle_name: profile.middle_name ?? (parts.length > 2 ? parts.slice(1, -1).join(' ') : ''), last_name: profile.last_name ?? (parts.length > 1 ? parts.at(-1) : ''), address_line: profile.address_line ?? profile.location ?? '' };
}
export function personalPayload(profile) {
  return { ...profile, name: [profile.first_name, profile.middle_name, profile.last_name].filter(Boolean).join(' '), location: [profile.address_line, profile.city, profile.state, profile.postal_code, profile.country].filter(Boolean).join(', ') };
}
export function countryAuthorization(details = {}, country) {
  return details.work_authorizations?.[country] || (country === 'United States' ? { citizen: details.us_citizen || '', authorized: details.us_work_authorized || '', requires_sponsorship: details.requires_sponsorship || '', basis: '' } : {});
}
export function employmentRows(details = {}) {
  const rows = [['Countries where you want to work', list(details.work_countries).join(', ')]];
  for (const country of list(details.work_countries)) {
    const auth = countryAuthorization(details, country);
    rows.push([`Are you a citizen of ${country === 'United States' || country === 'United Kingdom' ? 'the ' : ''}${country}?`, auth.citizen], [`Are you legally authorized to work in ${country === 'United States' || country === 'United Kingdom' ? 'the ' : ''}${country}?`, auth.authorized], [`Will you now or in the future require employer sponsorship in ${country === 'United States' || country === 'United Kingdom' ? 'the ' : ''}${country}?`, auth.requires_sponsorship], [`${country}: Authorization basis`, auth.basis]);
  }
  if (!list(details.work_countries).length && (details.us_work_authorized || details.requires_sponsorship)) rows.push(['Are you legally authorized to work in the United States?', details.us_work_authorized], ['Will you now or in the future require employer sponsorship in the United States?', details.requires_sponsorship]);
  return [...rows, ...referenceQuestions.map(([key, label]) => [label, Array.isArray(details[key]) ? details[key].join(', ') : details[key]])];
}
export function moveRecord(records, from, to) {
  if (from === to || to < 0 || to >= records.length) return records;
  const next = [...records]; next.splice(to, 0, next.splice(from, 1)[0]); return next;
}

export function referenceEducationRecord(raw) {
  const record = educationRecord(raw);
  const match = record.degree_title.match(/^((?:B|M)\.?\s?(?:A|Sc|S|Eng)\.?|Ph\.?D\.?|MBA|BBA)\s+(?:in\s+)?(.+)$/i) || record.degree_title.match(/^(.+?)\s+in\s+(.+)$/i);
  return { ...record, degree_type: raw.degree_type ?? match?.[1] ?? record.degree_title, field: 'degree_type' in raw ? record.field : record.field || match?.[2] || '' };
}
export function referenceEducationPayload(record) {
  const { degree_type, ...rest } = referenceEducationRecord(record);
  return { ...rest, degree_title: [record.degree_type ?? degree_type, rest.field].filter(Boolean).join(' in ') };
}
