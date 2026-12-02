export function cvField(cv, anchor) {
  return anchor.split('.').reduce((value,key)=>value?.[key],cv);
}
export function boldRanges(cv,anchor,text) {
  const record=cv.text_formats?.[anchor];
  return record?.text===text && Array.isArray(record.bold)?record.bold:[];
}
export function setCvField(cv,anchor,value,ranges=[]) {
  const keys=anchor.split('.'),next={...cv};let node=next;
  keys.slice(0,-1).forEach(key=>{node[key]=Array.isArray(node[key])?[...node[key]]:{...node[key]};node=node[key];});
  node[keys.at(-1)]=value;
  const formats={...cv.text_formats};
  if(ranges.length)formats[anchor]={text:value,bold:ranges};else delete formats[anchor];
  next.text_formats=formats;
  return next;
}
export function reconcileTextFormats(previous,next) {
  if(!previous?.text_formats && !next.text_formats)return next;
  const fields={summary:next.summary};
  for(const key of ['experience','projects','education','custom'])for(const [i,entry] of (next[key] || []).entries())for(const [bi,text] of entry.bullets.entries())fields[`${key}.${i}.bullets.${bi}`]=text;
  const formats={};
  for(const [anchor,record] of Object.entries(next.text_formats || previous?.text_formats || {})){
    if(!record || typeof record.text!=='string' || !Array.isArray(record.bold))continue;
    if(fields[anchor]===record.text)formats[anchor]=record;
    else {
      const candidates=Object.keys(fields).filter(key=>key.split('.')[0]===anchor.split('.')[0] && fields[key]===record.text && cvField(previous,key)!==record.text);
      if(candidates.length===1)formats[candidates[0]]=record;
    }
  }
  const result={...next};if(Object.keys(formats).length)result.text_formats=formats;else delete result.text_formats;return result;
}
const escape=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function textSegments(text,ranges=[]) {
  const valid=ranges.filter(r=>Array.isArray(r)&&r.length===2&&Number.isInteger(r[0])&&Number.isInteger(r[1])&&r[0]>=0&&r[1]>r[0]&&r[1]<=text.length).sort((a,b)=>a[0]-b[0]);
  const merged=[];for(const range of valid){const last=merged.at(-1);if(last&&range[0]<=last[1])last[1]=Math.max(last[1],range[1]);else merged.push([...range]);}
  const parts=[];let offset=0;for(const [start,end] of merged){if(start>offset)parts.push({text:text.slice(offset,start),bold:false});parts.push({text:text.slice(start,end),bold:true});offset=end;}if(offset<text.length)parts.push({text:text.slice(offset),bold:false});return parts;
}
export function formattedText(text,ranges=[]) {return textSegments(text,ranges).map(p=>p.bold?`<strong>${escape(p.text)}</strong>`:escape(p.text)).join('');}
