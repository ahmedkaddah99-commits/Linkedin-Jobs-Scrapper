import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { formattedText } from '../../lib/cvTextFormatting.js';

function readField(root) {
  let text='';const ranges=[];
  function walk(node,bold=false){
    if(node.nodeType===3){const start=text.length;text+=node.textContent;if(bold&&text.length>start)ranges.push([start,text.length]);return;}
    if(node.nodeName==='BR'){text+='\n';return;}
    const strong=bold || ['B','STRONG'].includes(node.nodeName) || node.style?.fontWeight==='bold' || Number(node.style?.fontWeight)>=600;
    for(const child of node.childNodes)walk(child,strong);
    if(node!==root && ['P','DIV'].includes(node.nodeName)&&node.nextSibling)text+='\n';
  }
  walk(root);return {text,ranges};
}
export default function CvTextField({value='',ranges=[],label,anchor,onChange,onSelect,multiline=false,as:Tag='div',className='',side=false}) {
  const ref=useRef(null),savedRange=useRef(null);const [bubble,setBubble]=useState(null);
  const html=formattedText(value,ranges);
  useEffect(()=>{if(ref.current && document.activeElement!==ref.current && ref.current.innerHTML!==html)ref.current.innerHTML=html;},[html]);
  useEffect(()=>{
    function select(){const selection=window.getSelection();if(!multiline || !selection?.rangeCount || selection.isCollapsed || !ref.current?.contains(selection.anchorNode) || !ref.current.contains(selection.focusNode)){setBubble(null);return;}const range=selection.getRangeAt(0);savedRange.current=range.cloneRange();const rect=range.getBoundingClientRect();setBubble({top:Math.max(4,rect.top-42),left:Math.max(8,Math.min(window.innerWidth-48,rect.left+rect.width/2-18)),pressed:document.queryCommandState('bold')});}
    document.addEventListener('selectionchange',select);return()=>document.removeEventListener('selectionchange',select);
  },[multiline]);
  function commit(){const result=readField(ref.current);onChange(result.text,result.ranges);}
  function bold(){if(savedRange.current){const selection=window.getSelection();selection.removeAllRanges();selection.addRange(savedRange.current);}document.execCommand('bold');commit();}
  return <><Tag ref={ref} role="textbox" aria-label={label} aria-multiline={multiline} contentEditable suppressContentEditableWarning
    {...(side?{'data-editor-anchor':anchor}:{'data-preview-anchor':anchor})} data-placeholder={label.replace(/^.*?\d+\s+(?=[A-Za-z])/,'')} className={className}
    onFocus={()=>onSelect?.(anchor)} onInput={commit} onBlur={()=>{setBubble(null);ref.current.style.removeProperty('font-weight');ref.current.innerHTML=html;}}
    onDrop={e=>e.preventDefault()}
    onPaste={e=>{e.preventDefault();const selection=window.getSelection();if(!selection?.rangeCount)return;const range=selection.getRangeAt(0);range.deleteContents();const node=document.createTextNode(e.clipboardData.getData('text/plain'));range.insertNode(node);range.setStartAfter(node);range.collapse(true);selection.removeAllRanges();selection.addRange(range);commit();}}
    onKeyDown={e=>{if((e.ctrlKey || e.metaKey)&&e.key.toLowerCase()==='b'){e.preventDefault();if(multiline){savedRange.current=window.getSelection()?.rangeCount?window.getSelection().getRangeAt(0).cloneRange():null;bold();}}if(!multiline && e.key==='Enter'){e.preventDefault();e.currentTarget.blur();}if(e.key==='Escape')e.currentTarget.blur();}}/>
    {bubble && createPortal(<button type="button" className="cv-bold-bubble" aria-label="Bold selected text" aria-pressed={bubble.pressed} style={{top:bubble.top,left:bubble.left}} onMouseDown={e=>e.preventDefault()} onClick={bold}>B</button>,ref.current?.closest('[role="dialog"]') || document.body)}
  </>;
}
