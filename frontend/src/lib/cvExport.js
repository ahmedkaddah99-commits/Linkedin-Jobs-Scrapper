import { boldRanges, formattedText } from './cvTextFormatting.js';
export const SECTION_LABELS = { summary: 'Professional summary', experience: 'Professional experience', projects: 'Projects', skills: 'Skills', education: 'Education', languages: 'Languages', custom: 'Additional information' };
const clean = value => String(value ?? "").trim();
const list = value => Array.isArray(value) ? value : [];
const escape = value => clean(value).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
export function buildCvExport(cv, { font = 'serif', accent = '#164e63' } = {}) {
  const body = (cv.order || Object.keys(SECTION_LABELS)).map(key => {
    const value = cv[key];
    if (!value || Array.isArray(value) && !value.length) return '';
    let content = '';
    if (key === 'summary') content = `<p>${formattedText(value,boldRanges(cv,'summary',value))}</p>`;
    else if (key === 'skills' || key === 'languages') content = `<p>${value.map(escape).join(' · ')}</p>`;
    else content = value.map((e,ei) => {
      let link='';
      if(e.url){try{const url=new URL(/^[a-z][a-z0-9+.-]*:/i.test(e.url)?e.url:'https://'+e.url);link=['http:','https:'].includes(url.protocol)?`<a href="${escape(url.href)}">${escape(e.url)}</a>`:escape(e.url);}catch{link=escape(e.url);}}
      return `<section class="entry"><header><strong>${escape(e.company || e.title)}</strong><span>${escape(e.period)}</span></header>${e.company ? `<p class="role">${escape(e.title)}</p>` : ''}${e.location?`<p>${escape(e.location)}</p>`:''}${link?`<p>${link}</p>`:''}${e.summary?`<p>${escape(e.summary)}</p>`:''}<ul>${list(e.bullets).map((b,bi) => `<li>${formattedText(b,boldRanges(cv,`${key}.${ei}.bullets.${bi}`,b))}</li>`).join('')}</ul></section>`;
    }).join('');
    return `<section><h2>${escape(cv.section_titles?.[key] || SECTION_LABELS[key])}</h2>${content}</section>`;
  }).join('');
  const color = /^#[0-9a-f]{6}$/i.test(accent) ? accent : '#164e63';
  const contacts = [escape(cv.location), cv.email ? '<a href="mailto:' + escape(cv.email) + '">' + escape(cv.email) + '</a>' : '', escape(cv.phone), ...[cv.linkedin_url, cv.website, cv.github_url].filter(Boolean).map(value => {
    try { const url = new URL(/^[a-z][a-z0-9+.-]*:/i.test(value) ? value : 'https://' + value); return ['http:', 'https:'].includes(url.protocol) ? '<a href="' + escape(url.href) + '">' + escape(value) + '</a>' : escape(value); }
    catch { return escape(value); }
  })].filter(Boolean).join(' | ');
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>${escape(cv.name)} — CV</title><style>@page{size:A4;margin:14mm}*{box-sizing:border-box}body{font-family:${font === 'sans' ? 'Arial,sans-serif' : 'Georgia,serif'};font-size:10pt;line-height:1.3;color:#17212b;max-width:180mm;margin:24px auto;padding:0 10px}h1{text-align:center;font-size:25pt;margin:0 0 4px}h2{color:${color};font-size:11pt;text-transform:uppercase;border-bottom:1px solid ${color};margin:14px 0 6px;break-after:avoid}p{margin:4px 0;orphans:3;widows:3}.contact,.headline{text-align:center;overflow-wrap:anywhere}a{color:inherit;text-decoration:none}.entry{margin:9px 0}header{display:flex;justify-content:space-between;gap:12px;break-after:avoid}.role{font-style:italic;break-after:avoid}ul{padding-left:18px;margin:5px 0}li{margin:2px 0;break-inside:avoid}h1,h2{break-inside:avoid}@media print{body{padding:0;margin:0;max-width:none}}</style></head><body><h1>${escape(cv.name)}</h1><p class="headline">${escape(cv.headline)}</p><p class="contact">${contacts}</p>${body}</body></html>`;
}
