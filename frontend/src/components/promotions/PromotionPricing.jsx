import { useEffect, useState } from 'react';
import { useSession } from '../../context/SessionContext';
import { useApiResource } from '../../hooks/useApiResource';
import { billingFeatures, billingMessage } from '../../lib/billingPresentation';
import './promotionPricing.css';

const periods = { one_month: 'month', three_months: '3 months', one_week: 'week' };
const names = { one_month: 'Monthly', three_months: 'Quarterly', one_week: 'Weekly' };
const offerOrder = ['one_month', 'three_months', 'one_week'];
const allowance = value => Number(value) === -1 ? 'Unlimited' : Number(value) > 0 ? String(value) : '—';
const money = (value, currency) => new Intl.NumberFormat('en-US', { style: 'currency', currency: currency || 'USD' }).format(value);

function timeRemaining(endsAt, now) {
  const milliseconds = Date.parse(endsAt || '') - now;
  if (!Number.isFinite(milliseconds) || milliseconds <= 0) return 'Offer ended';
  const minutes = Math.ceil(milliseconds / 60000);
  return [`${Math.floor(minutes / 1440)}d`, String(Math.floor(minutes / 60) % 24).padStart(2, '0'), String(minutes % 60).padStart(2, '0')];
}

export default function PromotionPricing({ campaign, onClose, onAction }) {
  const { request, user } = useSession();
  const [now, setNow] = useState(Date.now);
  const [checkout, setCheckout] = useState({ offerId: '', error: '' });
  const plansResource = useApiResource(() => request('/billing/plans'), [request], {
    cacheKey: 'billing:plans', staleMs: Infinity, backgroundRefresh: false,
  });
  const subscription = useApiResource(() => request('/billing/subscription'), [request], {
    cacheKey: 'billing:subscription', staleMs: 300000,
  });
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const plans = Array.isArray(plansResource.data?.plans) ? plansResource.data.plans : [];
  const paid = plans.find(plan => plan.plan_id === 'runr_pro');
  const free = plans.find(plan => plan.plan_id === 'free');
  const features = billingFeatures(plans);
  const planId = String(subscription.data?.plan_id || user?.plan_id || '').toLowerCase();
  const alreadyPaid = ['runr_pro', 'pro', 'business', 'launch', 'momentum', 'scale'].includes(planId);
  const loading = plansResource.loading || subscription.loading;
  const loadError = plansResource.error || subscription.error;
  const discountPercent = Math.min(100, Math.max(0, Number(campaign?.discount_percent) || 0));
  const expiry = Date.parse(campaign?.ends_at || '');
  const expired = !Number.isFinite(expiry) || expiry <= now;
  const offers = offerOrder.map(id => paid?.offers?.find(offer => offer.offer_id === id)).filter(Boolean);

  async function retryLoading() {
    await Promise.allSettled([plansResource.refresh(), subscription.refresh()]);
  }
  async function startCheckout(offer) {
    const promotional = offer.offer_id === 'three_months';
    if (checkout.offerId || loading || loadError || alreadyPaid || (promotional && expired)) return;
    setCheckout({ offerId: offer.offer_id, error: '' });
    if (promotional) onAction?.('offer_clicked');
    try {
      const payload = await request('/billing/checkout', {
        method: 'POST',
        body: {
          plan_id: 'runr_pro', offer_id: offer.offer_id,
          source_page: campaign?.campaign_id || '/pricing',
          ...(promotional ? { campaign_id: campaign.campaign_id } : {}),
        },
      });
      const checkoutUrl = new URL(payload?.checkout_url);
      if (checkoutUrl.protocol !== 'https:' || checkoutUrl.username || checkoutUrl.password) throw new Error('Unable to start checkout. Please try again.');
      window.location.assign(checkoutUrl.href);
    } catch (error) {
      setCheckout({ offerId: '', error: billingMessage(error, 'Unable to start checkout. Please try again.') });
    }
  }

  const remaining = timeRemaining(campaign?.ends_at, now);
  const quarter = paid?.offers?.find(offer => offer.offer_id === 'three_months');
  return <section className="runr-promotion-pricing" aria-label="Runr Sprint promotion details">
    <button className="runr-promotion-pricing-close" type="button" aria-label="Close promotion details" onClick={onClose}>×</button>
    <header className="runr-promotion-pricing-heading">
      <h1>Get 3x More Interviews with <span>RUNR SPRINT</span></h1>
      <p>Stronger resumes + Faster applications + Live coach support—all less than $1 a day.</p>
      <div className="runr-promotion-pricing-countdown"><img src="/promotion/thanksgiving.svg" alt="" /><span>{campaign?.title || 'Thanksgiving Sale'} Ends in</span><span className="runr-promotion-pricing-clock" role="timer" aria-live="off">{Array.isArray(remaining) ? remaining.map((part, index) => <span className="runr-promotion-pricing-clock-part" key={index}>{index ? <i>:</i> : null}<b>{part}</b></span>) : remaining}</span></div>
    </header>
    {loading ? <p className="runr-promotion-pricing-status" role="status">Loading plans…</p> : null}
    {loadError ? <div className="runr-promotion-pricing-status" role="alert"><p>{billingMessage(loadError, 'Plans are temporarily unavailable.')}</p><button type="button" onClick={retryLoading}>Retry</button></div> : null}
    {checkout.error ? <p className="runr-promotion-pricing-status" role="alert">{checkout.error}</p> : null}
    {!loading && !loadError && !paid ? <div className="runr-promotion-pricing-status" role="alert"><p>Plans are temporarily unavailable.</p><button type="button" onClick={retryLoading}>Retry</button></div> : null}
    {paid ? <div className="runr-promotion-pricing-comparison">
      <div className="runr-promotion-pricing-paid">
        <div className="runr-promotion-pricing-offers">{offers.map(offer => {
          const promotional = offer.offer_id === 'three_months';
          const base = Number(offer.price || 0);
          const price = promotional ? Math.round(Math.round(base * 100) * (1 - discountPercent / 100)) / 100 : base;
          const currency = offer.currency || paid.currency;
          return <article className={promotional ? 'is-featured' : ''} key={offer.offer_id}>
            {promotional ? <span className="runr-promotion-pricing-value">MOST VALUE {'\u{1F525}'}</span> : null}
            <div className="runr-promotion-pricing-card-heading"><h2>{names[offer.offer_id]}</h2>{promotional ? <span className="runr-promotion-pricing-saving">Save {discountPercent}%</span> : null}</div>
            <div className="runr-promotion-pricing-price-details"><p className="runr-promotion-pricing-standard">{promotional ? <del>{money(base, currency)}/{periods[offer.offer_id]}</del> : `Regular ${offer.offer_id === 'one_week' ? 'weekly' : 'monthly'} price`}</p>
            <p className="runr-promotion-pricing-price">{money(price, currency)}<small>/{periods[offer.offer_id]}</small></p>
            <p className="runr-promotion-pricing-billing">{promotional ? 'For your first 3 months' : `Regular ${offer.offer_id === 'one_week' ? 'weekly' : 'monthly'} billing`}</p></div>
            <button type="button" disabled={loading || Boolean(loadError) || Boolean(checkout.offerId) || alreadyPaid || (promotional && expired)} onClick={() => startCheckout(offer)}>{checkout.offerId === offer.offer_id ? 'Preparing checkout…' : alreadyPaid ? 'Your Current Plan' : promotional && expired ? 'Offer ended' : promotional ? `Get ${discountPercent}% Off Now` : 'Upgrade Now'}</button>
          </article>;
        })}</div>
        {quarter ? <p className="runr-promotion-pricing-renewal">Quarterly renews at {money(Number(quarter.price || 0), quarter.currency || paid.currency)} every 3 months after the first period.</p> : null}
        <h3>All features included in <strong>{paid.display_name || 'Runr Sprint'}</strong></h3>
        {features.map(feature => <div className="runr-promotion-pricing-feature" key={feature.label}><span>{feature.label}</span><strong>{allowance(feature.paid)}</strong></div>)}
      </div>
      {free ? <div className="runr-promotion-pricing-free"><div className="runr-promotion-pricing-free-heading"><h2>Free Plan</h2><p className="runr-promotion-pricing-price">{money(0, free.currency)}</p><span>{alreadyPaid ? 'Free access' : 'Your Current Plan'}</span></div><div className="runr-promotion-pricing-feature-spacer" />{features.map(feature => <div className="runr-promotion-pricing-feature" key={feature.label}><span>{feature.label}</span><strong>{allowance(feature.free)}</strong></div>)}</div> : null}
    </div> : null}
    <section className="runr-promotion-pricing-shared"><h2>Accessible to All Plans</h2><p>Tools to make your job search easier and faster.</p><div>{['Job Board Access', 'Job Match Scores', 'Advanced Job Filtering', 'Job Tracking', 'Company Insights', 'Connection Directory'].map(feature => <span key={feature}>{feature}<i aria-hidden="true">✓</i></span>)}</div></section>
  </section>;
}

