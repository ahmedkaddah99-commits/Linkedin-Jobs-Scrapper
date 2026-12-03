export function buildLetterExport(text) {
  const escape = value => String(value).replace(/[&<>"']/g, character => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[character]));
  return `<!doctype html><html><head><meta charset="utf-8"><style>@page{size:A4;margin:18mm}*{box-sizing:border-box}html{background:white}body{margin:0;color:#171c1b;font:11pt/1.5 Arial,sans-serif}p{white-space:pre-wrap;margin:0 0 14pt;overflow-wrap:anywhere;orphans:3;widows:3}</style></head><body>${String(text).trim().split(/\n\s*\n/).map(paragraph => `<p>${escape(paragraph)}</p>`).join('')}</body></html>`;
}
export const letterStorageKey = (userId, jobId) => `runr.cover-letter.v1:${userId}:${jobId}`;
export function readLetter(userId, jobId) {
  try {
    const saved=JSON.parse(localStorage.getItem(letterStorageKey(userId,jobId)) || 'null');
    if(saved) return saved;
    const previous=JSON.parse(localStorage.getItem(`runr.preparation.v1:${userId}:${jobId}`) || 'null');
    return previous?.drafts?.letter?.text ? {assetId:previous.assetId,text:previous.drafts.letter.text} : null;
  } catch {return null;}
}
