import { useEffect } from 'react';
import { createPortal } from 'react-dom';
import './successRibbon.css';

export default function SuccessRibbon({ notice, onClose }) {
  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(onClose, 3000);
    return () => window.clearTimeout(timer);
  }, [notice, onClose]);
  return notice ? createPortal(<div className="runr-success-ribbon" role="status" aria-live="polite">{notice.message}</div>, document.body) : null;
}
