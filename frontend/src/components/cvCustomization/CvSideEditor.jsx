import { useEffect, useState } from 'react';
import { SECTION_LABELS } from '../../lib/cvCustomization.js';
import { boldRanges, setCvField } from '../../lib/cvTextFormatting.js';
import CvTextField from './CvTextField.jsx';

export function EditorIcon({ name }) {
  const paths = { edit:'m16 3 5 5M3 21l5-1L21 7a2 2 0 0 0-5-5L3 15v6Z', delete:'M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7', arrow:'m6 9 6 6 6-6', order:'M8 4h.01M16 4h.01M8 9h.01M16 9h.01M8 14h.01M16 14h.01M8 19h.01M16 19h.01', add:'M12 5v14M5 12h14' };
  return <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name] || paths.arrow}/></svg>;
}

export function EditorText(props) { return <CvTextField {...props} side className="cv-editor-text"/>; }

const emptyEntry=()=>({title:'',company:'',period:'',location:'',url:'',bullets:['']});
const extras=['Certification','Achievements','Publications','Extracurricular Experience','Reference','Custom Structured Section','Custom Text Section'];
function EntryDates({period,onChange,onSelect,anchor,label}) {
  const parts=(period || '').match(/^(.*?)\s*[-–—]\s*(.*?)$/);
  const start=parts?parts[1]:'',end=parts?parts[2]:period || '';
  const set=(a,b)=>onChange(a || b?`${a} - ${b}`:'');
  return <div className="cv-editor-dates"><input aria-label={`${label} start date`} placeholder="Start Date" value={start} onFocus={()=>onSelect?.(anchor)} onChange={e=>set(e.target.value,end)}/><span aria-hidden="true">↔</span><input aria-label={`${label} end date`} placeholder="End Date" value={end} onFocus={()=>onSelect?.(anchor)} onChange={e=>set(start,e.target.value)}/></div>;
}
export default function CvSideEditor({cv,onChange,selection,onSelect,baseResumeUrl}) {
  const [open,setOpen]=useState({summary:true}),[entries,setEntries]=useState({}),[renaming,setRenaming]=useState(''),[adding,setAdding]=useState(false),[pending,setPending]=useState(null),[dragging,setDragging]=useState(null),[dropTarget,setDropTarget]=useState(null),[orderMenu,setOrderMenu]=useState('');
  const title=key=>cv.section_titles?.[key] || SECTION_LABELS[key];
  const replace=(key,value,anchor)=>onChange({...cv,[key]:value},{group:anchor});
  const updateEntry=(key,i,patch,anchor)=>replace(key,cv[key].map((e,n)=>n===i?{...e,...patch}:e),anchor);
  const move=(items,from,to)=>{const next=[...items];next.splice(to,0,next.splice(from,1)[0]);return next;};
  const selectedSection=selection?.split('.')[0],selectedEntry=Number(selection?.split('.')[1]);
  useEffect(()=>{if(!selection)return;const [field,index]=selection.split('.'),section=['name','headline','email','phone','location','linkedin_url','github_url','website'].includes(field)?'personal':field;setOpen(current=>({...current,[section]:true}));if(index!==undefined && !Number.isNaN(Number(index)))setEntries(current=>({...current,[`${section}.${index}`]:true}));},[selection]);
  const isOpen=key=>open[key] ?? selectedSection===key;
  const isEntryOpen=(key,i)=>entries[`${key}.${i}`] ?? (selectedSection===key && selectedEntry===i);
  function toggleSection(key){const expanding=!isOpen(key);setOpen({...open,[key]:expanding});if(expanding)onSelect?.(key);}
  function toggleEntry(key,i){const expanding=!isEntryOpen(key,i);setEntries({...entries,[`${key}.${i}`]:expanding});if(expanding)onSelect?.(`${key}.${i}`);}
  function reorder(from,to){
    if(!from || !to || from.section!==to.section || from.entry!==to.entry || from.index===to.index)return;
    if(from.section==='order')replace('order',move(cv.order,from.index,to.index));
    else if(from.entry==null)replace(from.section,move(cv[from.section],from.index,to.index));
    else updateEntry(from.section,from.entry,{bullets:move(cv[from.section][from.entry].bullets,from.index,to.index)});
    onSelect?.(from.section==='order'?cv.order[from.index]:from.entry==null?`${from.section}.${to.index}`:`${from.section}.${from.entry}.bullets.${to.index}`);
    setDragging(null);
    setDropTarget(null);
  }
  function startDrag(e,meta,id){
    e.stopPropagation();setDragging(meta);setOrderMenu('');
    e.dataTransfer.effectAllowed='move';e.dataTransfer.setData('application/x-runr-cv-item',id);
    const selector=meta.section==='order'?'[data-editor-section]':meta.entry!=null || ['skills','languages'].includes(meta.section)?'.cv-editor-line':'.cv-editor-entry';
    const card=e.currentTarget.closest(selector);
    if(card){const box=card.getBoundingClientRect();e.dataTransfer.setDragImage(card,e.clientX-box.left,e.clientY-box.top);}
  }
  function handle(meta,label,total){
    const id=`${meta.section}-${meta.entry ?? ''}-${meta.index}`;
    return <span className="cv-order-control"><button type="button" className="cv-editor-icon cv-grip" aria-label={`Reorder ${label}`} draggable onDragStart={e=>startDrag(e,meta,id)} onDragEnd={()=>{setDragging(null);setDropTarget(null);}} onClick={()=>setOrderMenu(orderMenu===id?'':id)} onKeyDown={e=>{if(e.altKey && ['ArrowUp','ArrowDown'].includes(e.key)){e.preventDefault();reorder(meta,{...meta,index:Math.max(0,Math.min(total-1,meta.index+(e.key==='ArrowUp'?-1:1)))});}}}><EditorIcon name="order"/></button>{orderMenu===id && <span className="cv-order-menu"><button type="button" disabled={!meta.index} onClick={()=>{reorder(meta,{...meta,index:meta.index-1});setOrderMenu('');}}>Move up</button><button type="button" disabled={meta.index===total-1} onClick={()=>{reorder(meta,{...meta,index:meta.index+1});setOrderMenu('');}}>Move down</button></span>}</span>;
  }
  const sameList=meta=>dragging?.section===meta.section && dragging?.entry===meta.entry;
  const sameItem=(a,b)=>a && b && a.section===b.section && a.entry===b.entry && a.index===b.index;
  const drop=meta=>({'data-drag-source':sameItem(dragging,meta)?'true':undefined,'data-drop-side':sameItem(dropTarget,meta)&&!sameItem(dragging,meta)?dragging.index<meta.index?'after':'before':undefined,
    onDragOver:e=>{if(!sameList(meta))return;e.preventDefault();e.stopPropagation();e.dataTransfer.dropEffect='move';setDropTarget(current=>sameItem(current,meta)?current:meta);},
    onDrop:e=>{if(!sameList(meta))return;e.preventDefault();e.stopPropagation();reorder(dragging,meta);}});
  const input=(anchor,value,label,_update,multiline=false)=><EditorText key={anchor} anchor={anchor} value={value || ''} ranges={boldRanges(cv,anchor,value || '')} label={label} onChange={(v,ranges)=>onChange(setCvField(cv,anchor,v,ranges),{group:anchor})} multiline={multiline} onSelect={onSelect}/>;
  function entryFields(key,i,entry){
    const control=(name,label)=>input(`${key}.${i}.${name}`,entry[name],`${title(key)} ${i+1} ${label}`);
    const dates=<EntryDates period={entry.period} anchor={`${key}.${i}.period`} label={`${title(key)} ${i+1}`} onSelect={onSelect} onChange={v=>updateEntry(key,i,{period:v},`${key}.${i}.period`)}/>;
    if(key==='experience')return <>{control('company','Organization')}{dates}{control('location','Location')}{control('title','Job title')}{control('summary','Summary')}</>;
    if(key==='projects')return <>{control('title','Project name')}{control('url','Link')}{dates}{control('location','Location')}{control('company','Organization')}</>;
    return <>{control('company',key==='education'?'Institution':'Organization')}{dates}{control('title',key==='education'?'Degree':'Title')}{control('location','Location')}{control('url','Link')}</>;
  }
  function remove(){if(pending.entry!=null)replace(pending.section,cv[pending.section].filter((_,i)=>i!==pending.entry));else replace('order',cv.order.filter(k=>k!==pending.section));setPending(null);}
  return <div className="cv-side-editor cv-card-editor">
    <div className="cv-editor-note">Edits here apply only to this resume.{baseResumeUrl && <a href={baseResumeUrl}>Edit Base Resume</a>}</div>
    <section className="cv-editor-card"><header><button type="button" className="cv-editor-heading" aria-expanded={isOpen('personal')} onClick={()=>setOpen({...open,personal:!isOpen('personal')})}>PERSONAL INFO</button><button type="button" className="cv-editor-icon" aria-label="Expand personal info" onClick={()=>setOpen({...open,personal:!isOpen('personal')})}><EditorIcon name="arrow"/></button></header>{isOpen('personal') && <div className="cv-editor-card-body">{[['name','Full name'],['headline','Headline'],['email','Email'],['phone','Phone'],['location','Location'],['linkedin_url','LinkedIn URL'],['website','Website'],['github_url','GitHub URL']].map(([key,label])=><label key={key}>{label}{input(key,cv[key],label,v=>replace(key,v,key))}</label>)}</div>}</section>
    {cv.order.map((key,si)=><section key={key} className={`cv-editor-card ${selectedSection===key?'is-selected':''}`} data-editor-section={key} {...drop({section:'order',index:si})}>
      <header>{handle({section:'order',index:si},`${title(key)} section`,cv.order.length)}{renaming===key?<input autoFocus aria-label={`Rename ${title(key)} section`} defaultValue={title(key)} maxLength={80} onBlur={e=>{const value=e.target.value.trim();if(value)onChange({...cv,section_titles:{...cv.section_titles,[key]:value}});setRenaming('');}} onKeyDown={e=>{if(e.key==='Enter')e.currentTarget.blur();if(e.key==='Escape'){e.currentTarget.value=title(key);e.currentTarget.blur();}}}/>:<button type="button" className="cv-editor-heading" aria-expanded={isOpen(key)} onClick={()=>toggleSection(key)}>{title(key).toUpperCase()}</button>}
        <button type="button" className="cv-editor-icon" aria-label={`Rename ${title(key)} section`} onClick={()=>setRenaming(key)}><EditorIcon name="edit"/></button><button type="button" className="cv-editor-icon" aria-label={`Delete ${title(key)} section`} disabled={cv.order.length===1} onClick={()=>setPending({section:key})}><EditorIcon name="delete"/></button><button type="button" className={`cv-editor-icon cv-chevron ${isOpen(key)?'is-open':''}`} aria-label={`${isOpen(key)?'Collapse':'Expand'} ${title(key)}`} onClick={()=>toggleSection(key)}><EditorIcon name="arrow"/></button>
      </header>
      {isOpen(key) && <div className="cv-editor-card-body">{key==='summary'?input('summary',cv.summary,'Professional summary',v=>replace('summary',v,'summary'),true)
        :['skills','languages'].includes(key)?<>{cv[key].map((value,i)=><div className="cv-editor-line" key={i} {...drop({section:key,index:i})}>{handle({section:key,index:i},`${key} ${i+1}`,cv[key].length)}{input(`${key}.${i}`,value,`${title(key)} ${i+1}`,v=>replace(key,cv[key].map((x,n)=>n===i?v:x),`${key}.${i}`))}<button type="button" className="cv-editor-icon cv-line-delete" aria-label={`Remove ${key} ${i+1}`} onClick={()=>replace(key,cv[key].filter((_,n)=>n!==i))}><EditorIcon name="delete"/></button></div>)}<button type="button" className="cv-editor-add" onClick={()=>replace(key,[...cv[key],''])}><EditorIcon name="add"/>Add</button></>
          :<>{cv[key].map((entry,i)=><section key={i} className={`cv-editor-entry ${selectedSection===key && selectedEntry===i?'is-selected':''}`} {...drop({section:key,index:i})}><header>{handle({section:key,index:i},`${key} ${i+1}`,cv[key].length)}<button type="button" className="cv-editor-heading" aria-expanded={isEntryOpen(key,i)} onClick={()=>toggleEntry(key,i)}>{entry.company || entry.title || `New ${key==='experience'?'experience':key==='education'?'education':'entry'}`}</button><button type="button" className="cv-editor-icon" aria-label={`Delete ${key} ${i+1}`} onClick={()=>setPending({section:key,entry:i})}><EditorIcon name="delete"/></button><button type="button" className={`cv-editor-icon cv-chevron ${isEntryOpen(key,i)?'is-open':''}`} aria-label={`${isEntryOpen(key,i)?'Collapse':'Expand'} ${key} ${i+1}`} onClick={()=>toggleEntry(key,i)}><EditorIcon name="arrow"/></button></header>
            {isEntryOpen(key,i) && <div className="cv-editor-entry-body">{entryFields(key,i,entry)}<div className="cv-bullet-list">{entry.bullets.map((bullet,bi)=><div className={`cv-editor-line ${selection===`${key}.${i}.bullets.${bi}`?'is-selected':''}`} key={bi} {...drop({section:key,entry:i,index:bi})}>{handle({section:key,entry:i,index:bi},`${key} ${i+1} bullet ${bi+1}`,entry.bullets.length)}{input(`${key}.${i}.bullets.${bi}`,bullet,`${key} ${i+1} bullet ${bi+1}`,v=>updateEntry(key,i,{bullets:entry.bullets.map((b,n)=>n===bi?v:b)},`${key}.${i}.bullets.${bi}`),true)}<button type="button" className="cv-editor-icon cv-line-delete" aria-label={`Remove ${key} ${i+1} bullet ${bi+1}`} onClick={()=>updateEntry(key,i,{bullets:entry.bullets.filter((_,n)=>n!==bi)})}><EditorIcon name="delete"/></button></div>)}</div><button type="button" className="cv-editor-add" onClick={()=>updateEntry(key,i,{bullets:[...entry.bullets,'']})}><EditorIcon name="add"/>Bullet point</button></div>}
          </section>)}<button type="button" className="cv-editor-add" onClick={()=>{const i=cv[key].length;replace(key,[...cv[key],emptyEntry()]);setEntries({...entries,[`${key}.${i}`]:true});onSelect?.(`${key}.${i}`);}}><EditorIcon name="add"/>Add</button></>}
      </div>}
    </section>)}
    <div className="cv-editor-add-section"><button type="button" className="cv-editor-add" aria-expanded={adding} onClick={()=>setAdding(!adding)}><EditorIcon name="add"/>Add</button>{adding && <div className="cv-section-menu">{Object.keys(SECTION_LABELS).filter(k=>!cv.order.includes(k)).map(key=><button type="button" key={key} onClick={()=>{replace('order',[...cv.order,key]);setOpen({...open,[key]:true});setAdding(false);}}><EditorIcon name="add"/>{title(key)}</button>)}{extras.map(label=><button type="button" key={label} onClick={()=>{onChange({...cv,order:cv.order.includes('custom')?cv.order:[...cv.order,'custom'],custom:[...cv.custom,{...emptyEntry(),title:label}]});setOpen({...open,custom:true});setEntries({...entries,[`custom.${cv.custom.length}`]:true});setAdding(false);}}><EditorIcon name="add"/>{label}</button>)}</div>}</div>
    {pending && <div className="cv-editor-confirm" role="alertdialog" aria-label="Confirm removal"><p>Delete {pending.entry!=null?'this entry':title(pending.section)}?</p><button type="button" onClick={()=>setPending(null)}>Cancel</button><button type="button" onClick={remove}>Delete</button></div>}
  </div>;
}
