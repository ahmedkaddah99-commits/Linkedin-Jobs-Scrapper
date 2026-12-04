import { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useLocation } from 'react-router-dom';
import { useSession } from '../../context/SessionContext';
import './promotions.css';

export function Countdown({ endsAt, boxes = false }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => { const timer = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(timer); }, []);
  const minutes = Math.max(0, Math.floor((Date.parse(endsAt) - now) / 60000));
  const days = Math.floor(minutes / 1440), hours = Math.floor(minutes / 60) % 24, rest = minutes % 60;
  return <span className={boxes ? 'sales-clock-boxes' : 'sales-clock'} role="timer" aria-live="off" aria-label={`Ends in ${days}d ${hours}h ${rest}m`}>{boxes ? <><span>{days}d</span><b>:</b><span>{String(hours).padStart(2, '0')}</span><b>:</b><span>{String(rest).padStart(2, '0')}</span></> : `Ends in ${days}d ${hours}h ${rest}m`}</span>;
}

export function SalePopup({ campaign, onClose, onDetails }) {
  const ref = useRef(null);
  useEffect(() => {
    const previous = document.activeElement, overflow = document.body.style.overflow;
    ref.current.showModal(); ref.current.focus({preventScroll:true}); document.body.style.overflow = 'hidden';
    return () => { document.body.style.overflow = overflow; previous?.isConnected && previous.focus({ preventScroll: true }); };
  }, []);
  return createPortal(<dialog ref={ref} tabIndex={-1} className="sales-popup" aria-label={campaign.title} onCancel={e => { e.preventDefault(); onClose(); }} onClick={e => { if (e.target === e.currentTarget) { const r = e.currentTarget.getBoundingClientRect(); if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) onClose(); } }}>
    <button className="sales-close" type="button" aria-label="Close" onClick={onClose}>×</button>
    <header className="sales-hero"><div className="sales-badges"><span>{campaign.title}</span><span>{campaign.badge_note}</span></div><h2 id="sales-title">{campaign.discount_percent}%<span> off</span></h2><p>{campaign.subtitle?.includes('3x more interviews') ? <>{campaign.subtitle.split('3x more interviews')[0]}<strong>3x more interviews</strong>{campaign.subtitle.split('3x more interviews')[1]}</> : campaign.subtitle}</p><img src="/promotion/thanksgiving.svg" alt="" width="99" height="59"/></header>
    <div className="sales-body"><section className="sales-benefits" aria-label="Sprint benefits"><h3>With Sprint You Can Get</h3><ul>{campaign.benefits.map((benefit, index) => <li key={index}><strong>{benefit.heading}</strong><span>{benefit.body}</span></li>)}</ul></section><div className="sales-actions"><button type="button" onClick={() => onDetails('offer_clicked')} className="sales-cta"><span>{campaign.cta}</span><Countdown endsAt={campaign.ends_at}/></button><button type="button" onClick={() => onDetails('details_clicked')} className="sales-details">Review details before payment.</button></div></div>
  </dialog>, document.body);
}

export default function PromotionCenter({ overlayOpen, onPricing, previewCampaign, onClosePreview }) {
  const { request, user } = useSession();
  const { pathname } = useLocation();
  const [snapshot, setSnapshot] = useState(null), [open, setOpen] = useState(false), [intent, setIntent] = useState(null), [clock, setClock] = useState(Date.now);
  const latest = useRef(null); latest.current = snapshot;
  const generation = useRef(0);
  const alive = useRef(false), claiming = useRef(false), impressions = useRef(new Set()), visitedDetail = useRef(false);
  const campaign = snapshot?.campaign;
  const id = campaign?.campaign_id;
  const active = campaign && Date.parse(campaign.ends_at) > clock;
  const previewActive = previewCampaign && Date.parse(previewCampaign.ends_at) > clock;
  const ribbonCampaign = previewActive ? previewCampaign : campaign;
  const ribbonVisible = Boolean(previewActive || (active && snapshot?.show_banner));
  const send = useCallback(async (event, trigger = '', placement = '') => {
    if (!id) return null;
    const epoch = generation.current;
    try { const result = await request('/promotions/events', { method: 'POST', body: { campaign_id: id, event, trigger, placement } }); if (alive.current && epoch === generation.current) { setSnapshot(result); return result; } return null; } catch { return null; }
  }, [id, request]);
  useEffect(() => {
    let current = true; generation.current += 1; alive.current = true; setSnapshot(null); setOpen(false); setIntent(null); impressions.current.clear();
    const refresh = () => request('/promotions').then(result => { if (current) setSnapshot(result); }).catch(() => undefined);
    const focus = () => { if (!document.hidden) refresh(); };
    refresh(); const timer = setInterval(refresh, 300000); window.addEventListener('focus', focus);
    return () => { current = false; alive.current = false; clearInterval(timer); window.removeEventListener('focus', focus); };
  }, [request, user?.user_id, user?.plan_id]);
  useEffect(() => { const timer = setInterval(() => setClock(Date.now()), 1000); return () => clearInterval(timer); }, []);
  useEffect(() => {
    const visible = ribbonVisible;
    document.documentElement.style.setProperty('--runr-promotion-height', visible ? '40px' : '0px');
    return () => document.documentElement.style.removeProperty('--runr-promotion-height');
  }, [ribbonVisible]);
  useEffect(() => {
    if (!active || !snapshot.show_banner || impressions.current.has(id)) return;
    impressions.current.add(id); send('banner_shown', '', 'banner');
  }, [active, id, send, snapshot]);
  useEffect(() => {
    if (!id) return;
    if (/^\/jobs\/.+/.test(pathname)) { visitedDetail.current = true; send('action', 'job_detail'); return; }
    if (pathname !== '/jobs') return;
    const trigger = visitedDetail.current ? 'recommend_return' : 'recommend'; visitedDetail.current = false;
    const firstDay = latest.current?.delivery?.first_recommend_day;
    const today = new Date().toISOString().slice(0, 10);
    send('action', trigger).then(result => { if (alive.current && result?.allow_popup && (!firstDay || (trigger === 'recommend_return' && firstDay < today))) setIntent({ trigger, queuedAt: Date.now() }); });
  }, [id, pathname, send]);
  useEffect(() => {
    function activity(event) { const trigger = event.detail; if (['tour_exit', 'apply', 'tailor', 'autofill', 'job_detail'].includes(trigger)) send('action', trigger).then(result => { if (alive.current && result?.allow_popup && trigger !== 'job_detail' && (trigger === 'tour_exit' || (latest.current?.delivery?.first_recommend_day || '') < new Date().toISOString().slice(0,10))) setIntent({ trigger, queuedAt: Date.now() }); }); }
    window.addEventListener('runr:promotion-action', activity); return () => window.removeEventListener('runr:promotion-action', activity);
  }, [send]);
  useEffect(() => {
    if (!intent || !active || open || overlayOpen || claiming.current || document.querySelector('dialog[open], [role="dialog"][aria-modal="true"]')) return;
    if (!document.querySelector('.jobs-list-panel') && intent.trigger === 'recommend') return;
    claiming.current = true;
    let started = false;
    const timer = setTimeout(async () => {
      started = true;
      try { const result = await send('popup_shown', intent.trigger, 'popup'); if (alive.current && result?.accepted && result.allow_popup) setOpen(true); }
      finally { claiming.current = false; if (alive.current) setIntent(null); }
    }, Math.max(0, (campaign.popup_delay_ms || 0) - (Date.now() - intent.queuedAt)));
    return () => { clearTimeout(timer); if (!started) claiming.current = false; };
  }, [active, campaign, clock, intent, open, overlayOpen, send]);
  function close() { setOpen(false); setIntent(null); send('close_popup', '', 'popup'); }
  function details(event) { setOpen(false); setIntent(null); send(event, '', open ? 'popup' : 'banner'); onPricing(campaign); }
  return <>{ribbonVisible ? createPortal(<div className="sales-banner"><button className="sales-banner-link" type="button" onClick={() => previewActive ? onPricing(previewCampaign, {preview:true}) : details('details_clicked')}><span className="sales-banner-badge"><img src="/promotion/gift.svg" width="25" height="25" alt=""/><span className="sales-banner-title">{ribbonCampaign.banner_title}</span><Countdown endsAt={ribbonCampaign.ends_at} boxes/></span><span className="sales-banner-copy">Get <strong>{ribbonCampaign.discount_percent}% Off</strong> Your 3-Month Sprint Plan</span><span className="sales-banner-cta">Get {ribbonCampaign.discount_percent}% Off</span></button><button type="button" className="sales-banner-close" aria-label="Dismiss Thanksgiving offer" onClick={() => previewActive ? onClosePreview() : send('dismiss_banner', '', 'banner')}><svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M4.5 4.5L11.5 11.5M11.5 4.5L4.5 11.5" stroke="black" strokeWidth="1.5" strokeLinecap="round"/></svg></button></div>, document.body) : null}{active && open && !overlayOpen ? <SalePopup campaign={campaign} onClose={close} onDetails={details}/> : null}</>;
}
