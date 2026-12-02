import Icon from '../profile/ProfileIcon';

export default function SavedFiltersPanel({ items, activeId, modified, busy, error, onAdd, onActivate, onEdit }) {
  return <aside aria-label="Saved filters" className="jobs-saved-panel">
    <header><h2>Your Saved Filters</h2><button aria-label="Add saved filter" disabled={busy} onClick={onAdd} type="button">+</button></header>
    {error ? <p className="jobs-saved-panel__error" role="alert">{error}</p> : null}
    <div className="jobs-saved-panel__list">{items.map(item => <div className={`jobs-saved-filter ${item.filter_set_id === activeId ? 'is-active' : ''}`} key={item.filter_set_id}>
      <button aria-label={`Activate ${item.name}`} aria-pressed={item.filter_set_id === activeId && !modified} disabled={busy} onClick={() => onActivate(item)} title={item.name} type="button"><span>{item.name}</span>{item.filter_set_id === activeId && modified ? <span className="jobs-saved-filter__changed" title="Unsaved changes" aria-label="Unsaved changes">•</span> : null}</button>
      <button aria-label={`Edit ${item.name}`} disabled={busy} onClick={() => onEdit(item)} type="button"><Icon name="edit"/></button>
    </div>)}</div>
    {!items.length ? <button className="jobs-saved-panel__empty" onClick={onAdd} disabled={busy} type="button">Save your first search</button> : null}
  </aside>;
}
