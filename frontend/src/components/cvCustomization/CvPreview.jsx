import { useEffect, useRef } from 'react';
import { SECTION_LABELS } from '../../lib/cvCustomization.js';
import { boldRanges, cvField, setCvField, textSegments } from '../../lib/cvTextFormatting.js';
import CvTextField from './CvTextField.jsx';

function PaperField({ value='', ranges=[], original, anchor, label, active, editable, onSelect, onChange, as:Tag='span' }) {
  const common={'data-preview-anchor':anchor,'data-placeholder':label,className:`cv-preview-field ${active===anchor || active===anchor.split('.').slice(0,2).join('.') ? 'is-active':''} ${original!==undefined && original!==value ? 'is-changed':''}`};
  if(editable)return <CvTextField as={Tag} value={value} ranges={ranges} anchor={anchor} label={label} className={common.className} multiline={anchor==='summary' || anchor.includes('.bullets.')} onSelect={()=>onSelect(anchor,false)} onChange={onChange}/>;
  return <Tag {...common} role="button" tabIndex={0} aria-label={`Edit ${label}`} onClick={()=>onSelect(anchor,true)} onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();onSelect(anchor,true);}}}>{textSegments(value,ranges).map((part,i)=>part.bold?<strong key={i}>{part.text}</strong>:part.text)}</Tag>;
}

export default function CvPreview({cv,source,style,selection,onSelect,onChange,editable=false,highlightChanges=false}) {
  const root=useRef(null);
  useEffect(()=>{if(!selection)return;const elements=[...root.current.querySelectorAll('[data-preview-anchor]')];const target=elements.find(e=>e.dataset.previewAnchor===selection) || elements.find(e=>e.dataset.previewAnchor.startsWith(`${selection}.`));target?.scrollIntoView({block:'nearest',behavior:'instant'});},[selection]);
  const replace=(key,value,anchor)=>onChange({...cv,[key]:value},{group:anchor});
  const field=(anchor,value,label,_update,as='span',original)=> <PaperField key={anchor} anchor={anchor} value={value || ''} ranges={boldRanges(cv,anchor,value || '')} original={highlightChanges ? (original ?? cvField(source,anchor) ?? '') : undefined} label={label} active={selection} editable={editable} onSelect={onSelect} onChange={(v,ranges)=>onChange(setCvField(cv,anchor,v,ranges),{group:anchor})} as={as}/>;
  function entryField(key,i,entry,name,label,as='span') {const anchor=`${key}.${i}.${name}`;return field(anchor,entry[name],label,v=>replace(key,cv[key].map((e,n)=>n===i?{...e,[name]:v}:e),anchor),as,source?.[key]?.[i]?.[name]);}
  function addBullet(key,i){replace(key,cv[key].map((e,n)=>n===i?{...e,bullets:[...e.bullets,'']}:e));onSelect(`${key}.${i}.bullets.${cv[key][i].bullets.length}`,true);}
  function deleteBullet(key,i,bi){replace(key,cv[key].map((e,n)=>n===i?{...e,bullets:e.bullets.filter((_,j)=>j!==bi)}:e));}
  function moveBullet(key,i,bi,delta){const bullets=[...cv[key][i].bullets];[bullets[bi],bullets[bi+delta]]=[bullets[bi+delta],bullets[bi]];replace(key,cv[key].map((e,n)=>n===i?{...e,bullets}:e));onSelect(`${key}.${i}.bullets.${bi+delta}`,false);}
  return <article ref={root} className={`cv-document-preview cv-document-preview--${style.font} ${editable?'cv-document-preview--editing':''}`} style={{'--cv-accent':style.accent}} aria-label="Final CV export preview" title="Final CV export preview">
    {field('name',cv.name,'Full name',v=>replace('name',v,'name'),'h1')}
    {cv.headline && field('headline',cv.headline,'Headline',v=>replace('headline',v,'headline'),'p')}
    <div className="cv-preview-contact">{['location','email','phone','linkedin_url','website','github_url'].filter(key=>cv[key]).map(key=>field(key,cv[key],key,v=>replace(key,v,key)))}</div>
    {cv.order.map(key=><section key={key} className="cv-preview-section" data-preview-section={key}>
      <h2>{editable?<input aria-label={`Rename ${SECTION_LABELS[key]} on resume`} value={cv.section_titles?.[key] || SECTION_LABELS[key]} onChange={e=>onChange({...cv,section_titles:{...cv.section_titles,[key]:e.target.value}},{group:`section-title.${key}`})}/>:<button type="button" onClick={()=>onSelect(key,true)}>{cv.section_titles?.[key] || SECTION_LABELS[key]}</button>}</h2>
      {key==='summary'?field('summary',cv.summary,'Professional summary',v=>replace('summary',v,'summary'),'p',source?.summary)
        :['skills','languages'].includes(key)?<p className="cv-preview-tags">{cv[key].map((value,i)=>field(`${key}.${i}`,value,`${key} ${i+1}`,v=>replace(key,cv[key].map((s,n)=>n===i?v:s),`${key}.${i}`),'span',source?.[key]?.includes(value) ? value : ''))}</p>
          :cv[key].map((entry,i)=><section className="cv-preview-entry" key={i}><header>{entryField(key,i,entry,entry.company?'company':'title',`${key} ${i+1} organization`,'strong')}{entryField(key,i,entry,'period',`${key} ${i+1} dates`)}</header><div className="cv-preview-role-row">{entry.company && entryField(key,i,entry,'title',`${key} ${i+1} title`,'em')}{(entry.location || editable) && entryField(key,i,entry,'location',`${key} ${i+1} location`)}</div>{entry.url && entryField(key,i,entry,'url',`${key} ${i+1} link`,'p')}{(entry.summary || editable) && entryField(key,i,entry,'summary',`${key} ${i+1} summary`,'p')}<ul>{entry.bullets.map((bullet,bi)=><li key={bi}>{editable && <button type="button" className="cv-preview-grip" aria-label={`Move ${key} ${i+1} bullet ${bi+1} up`} disabled={!bi} onClick={()=>moveBullet(key,i,bi,-1)} title="Move up">⠿</button>}{field(`${key}.${i}.bullets.${bi}`,bullet,`${key} ${i+1} bullet ${bi+1}`,v=>replace(key,cv[key].map((e,n)=>n===i?{...e,bullets:e.bullets.map((b,j)=>j===bi?v:b)}:e),`${key}.${i}.bullets.${bi}`),'span',source?.[key]?.[i]?.bullets?.[bi])}{editable && <button type="button" className="cv-preview-delete" aria-label={`Delete ${key} ${i+1} bullet ${bi+1}`} onMouseDown={e=>e.preventDefault()} onClick={()=>deleteBullet(key,i,bi)}>×</button>}</li>)}</ul>{editable && <button type="button" className="cv-paper-add" onClick={()=>addBullet(key,i)}>+ Bullet Points</button>}</section>)}
    </section>)}
  </article>;
}
