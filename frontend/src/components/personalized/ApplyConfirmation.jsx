import {useEffect, useRef} from 'react';
import './applyConfirmation.css';
export default function ApplyConfirmation({onClose,onConfirm,busy}) {
  const dialog=useRef(null);
  useEffect(() => {dialog.current.showModal();},[]);
  return <dialog ref={dialog} className="applied-delete-dialog" aria-labelledby="apply-confirmation-title" onCancel={onClose}><button type="button" aria-label="Close application confirmation" onClick={onClose}>×</button><h2 id="apply-confirmation-title">Did you apply?</h2><p>Keep your application history up to date so you can follow your progress.</p><button type="button" disabled={busy} onClick={onConfirm}>{busy ? 'Saving…' : 'Yes, I applied!'}</button><button type="button" disabled={busy} onClick={onClose}>No, I didn’t apply</button></dialog>;
}
