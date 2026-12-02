import { useEffect, useId, useRef, useState } from 'react';
import Icon from './ProfileIcon';

export function ReferenceField({ label, required, children, className = '' }) {
  return <label className={`rp-field ${className}`}><span>{required ? <b aria-hidden="true">*</b> : null}{label}</span>{children}</label>;
}
export function ReferenceInput({ label, required, value, onChange, className, ...props }) {
  return <ReferenceField label={label} required={required} className={className}><input aria-label={label} required={required} value={value ?? ''} onChange={e => onChange(e.target.value)} {...props}/></ReferenceField>;
}
export function ReferenceSelect({ label, value = '', options, onChange, onSearch, placeholder = 'Select', required, disabled = false, searchable = false, creatable = false, multiple = false, className = '' }) {
  const [open, setOpen] = useState(false), [query, setQuery] = useState(''), [active, setActive] = useState(0);
  const root = useRef(null), id = useId();
  const values = multiple ? (Array.isArray(value) ? value : []) : [value];
  const labels = options.map(option => typeof option === 'string' ? { value: option, label: option } : option);
  const filtered = labels.filter(option => option.label.toLowerCase().includes(query.toLowerCase()));
  function choose(next) { onChange(multiple ? (values.includes(next) ? values.filter(v => v !== next) : [...values, next]) : next); setQuery(''); setOpen(multiple); setActive(0); }
  useEffect(() => { if (!open) return; function outside(e) { if (!root.current?.contains(e.target)) { setOpen(false); setQuery(''); } } document.addEventListener('pointerdown', outside); return () => document.removeEventListener('pointerdown', outside); }, [open]);
  function keyboard(e) {
    if (e.key === 'Escape' && open) { e.preventDefault(); e.stopPropagation(); setOpen(false); setQuery(''); }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); setOpen(true); setActive(index => Math.max(0, Math.min(filtered.length - 1, index + (e.key === 'ArrowDown' ? 1 : -1)))); }
    if (e.key === 'Enter' && open) { e.preventDefault(); if (filtered[active]) choose(filtered[active].value); else if (creatable && query.trim()) choose(query.trim()); }
  }
  const display = values.map(v => labels.find(option => option.value === v)?.label || v).filter(Boolean).join(', ');
  return <div ref={root} className={`rp-select-field ${className}`} onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) { setOpen(false); setQuery(''); } }}><label className="rp-field" htmlFor={id}><span>{required ? <b aria-hidden="true">*</b> : null}{label}</span></label><div className={`rp-select ${open ? 'is-open' : ''}`}>
    <input id={id} aria-label={label} role="combobox" disabled={disabled} aria-expanded={open} aria-controls={`${id}-options`} aria-autocomplete={searchable ? 'list' : 'none'} aria-activedescendant={open && filtered[active] ? `${id}-option-${active}` : undefined} aria-required={required} autoComplete="off" readOnly={!searchable} placeholder={placeholder} value={open && searchable ? query : display} onClick={() => { setOpen(!open); setQuery(''); setActive(0); }} onChange={e => { setQuery(e.target.value); onSearch?.(e.target.value); setOpen(true); setActive(0); if (creatable && !multiple) onChange(e.target.value); }} onKeyDown={keyboard}/><span className="rp-select-arrow" aria-hidden="true">▾</span>
    {open ? <div className="rp-select-menu" role="listbox" id={`${id}-options`} aria-multiselectable={multiple || undefined} aria-label={label}>{filtered.slice(0, 100).map((option, i) => <button key={option.value} id={`${id}-option-${i}`} role="option" aria-selected={values.includes(option.value)} className={i === active ? 'is-active' : ''} onMouseDown={e => e.preventDefault()} onClick={() => choose(option.value)} type="button">{option.label}{values.includes(option.value) ? <span aria-hidden="true">✓</span> : null}</button>)}{!filtered.length ? creatable && query.trim() ? <button type="button" role="option" aria-selected="false" onClick={() => choose(query.trim())}>Use “{query}”</button> : <p>No results</p> : null}</div> : null}
  </div></div>;
}

const monthLabels = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
export function ReferenceMonth({ label, value = '', onChange, disabled, min, max }) {
  const [open, setOpen] = useState(false), [year, setYear] = useState(Number(value.slice(0, 4)) || new Date().getFullYear());
  const root = useRef(null), id = useId();
  useEffect(() => { if (!open) return; function outside(e) { if (!root.current?.contains(e.target)) setOpen(false); } document.addEventListener('pointerdown', outside); return () => document.removeEventListener('pointerdown', outside); }, [open]);
  return <div className="rp-month" ref={root}><ReferenceField label={label}><span className="rp-month-input"><input aria-label={label} placeholder={`Select ${label.toLowerCase()}`} value={disabled ? '' : value} disabled={disabled} onFocus={() => setOpen(true)} onChange={e => onChange(e.target.value)} onKeyDown={e => { if (e.key === 'Escape' && open) { e.preventDefault(); e.stopPropagation(); setOpen(false); } }} aria-controls={open ? id : undefined} aria-expanded={open} autoComplete="off"/>{value && !disabled ? <button type="button" aria-label={`Clear ${label.toLowerCase()}`} onClick={() => { onChange(''); setOpen(false); }}>×</button> : <span aria-hidden="true">▾</span>}</span></ReferenceField>{open && !disabled ? <div className="rp-month-menu" id={id} role="group" aria-label={`${label} month picker`}><header><button type="button" aria-label="Previous year" onClick={() => setYear(year - 1)}>«</button><input aria-label="Year" type="number" value={year} onChange={e => setYear(Number(e.target.value))}/><button type="button" aria-label="Next year" onClick={() => setYear(year + 1)}>»</button></header><div>{monthLabels.map((month, i) => { const date = `${year}-${String(i + 1).padStart(2, '0')}`; return <button key={month} className={date === value ? 'is-selected' : ''} disabled={Boolean((min && date < min) || (max && date > max))} onClick={() => { onChange(date); setOpen(false); }} type="button">{month}</button>; })}</div></div> : null}</div>;
}

export function ReferenceSkills({ values, onChange }) {
  const [text, setText] = useState('');
  function add() { const skill = text.trim(); if (skill && !values.some(old => old.toLowerCase() === skill.toLowerCase())) onChange([...values, skill]); setText(''); }
  return <div className="rp-skills-editor">{values.map((skill, i) => <span key={`${i}-${skill}`} title={skill}><span>{skill}</span><button aria-label={`Remove ${skill}`} type="button" onClick={() => onChange(values.filter((_, n) => n !== i))}>×</button></span>)}<input aria-label="Skills" role="combobox" aria-expanded="false" placeholder="Add skill..." value={text} onChange={e => setText(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' || e.key === ',') { if (e.key === ',' && !text.trim()) return; if (e.key === 'Enter') { e.preventDefault(); add(); } } if (e.key === 'Backspace' && !text && values.length) onChange(values.slice(0, -1)); }} onBlur={add}/></div>;
}

export function RecordHeader({ label, index, length, onRemove, onMove, onDragStart, onDragEnd }) {
  return <header className="rp-record-header"><button type="button" className="rp-drag-handle" aria-label={`Reorder ${label} ${index + 1}`} title="Drag to reorder; use arrow keys to move" draggable onDragStart={onDragStart} onDragEnd={onDragEnd} onKeyDown={e => { if (['ArrowUp', 'ArrowDown'].includes(e.key)) { e.preventDefault(); const to = index + (e.key === 'ArrowUp' ? -1 : 1); if (to >= 0 && to < length) onMove(to); } }}><Icon name="grip"/></button><h3>{label} {index + 1}</h3><button type="button" className="rp-delete" aria-label={`Remove ${label.toLowerCase()} ${index + 1}`} onClick={onRemove}><Icon name="trash"/></button></header>;
}
