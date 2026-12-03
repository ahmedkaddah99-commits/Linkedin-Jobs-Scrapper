import { useClerk, useUser } from "@clerk/react";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useSession } from "../context/SessionContext";
import { useApiResource } from "../hooks/useApiResource";
import { billingMessage } from "../lib/billingPresentation";
import "../settings.css";
import JobAlertPreferences from "../components/JobAlertPreferences";

export default function SettingsPage({ onClose, initialTab = 'subscriptions' }) {
  const navigate = useNavigate();
  const { request, disconnect, refreshSession, user } = useSession();
  const { user: clerkUser } = useUser();
  const { openUserProfile } = useClerk();
  const [tab, setTab] = useState(initialTab);
  const [billingPortalState, setBillingPortalState] = useState({ loading: false, error: "" });
  const dialogRef = useRef(null);
  const close = () => onClose ? onClose() : navigate("/jobs");
  function manageAccount() {
    dialogRef.current.close();
    close();
    requestAnimationFrame(() => openUserProfile());
  }
  useEffect(() => { const dialog = dialogRef.current; dialog.showModal(); return () => dialog.close(); }, []);
  const settings = useApiResource(() => request("/settings"), [request], { cacheKey: "settings", staleMs: 30000 });
  const { data: subscriptionData, loading: usageLoading, error: usageError, refresh: refreshSubscription } = useApiResource(() => request("/billing/subscription"), [request], { cacheKey: "billing:subscription", staleMs: 300000 });
  async function refreshUsage() { await Promise.all([refreshSubscription(), refreshSession()]); }
  async function handleManageBilling() {
    setBillingPortalState({ loading: true, error: "" });
    try {
      const payload = await request("/billing/portal", { method: "POST", body: {} });
      if (!payload.portal_url) throw new Error("Unable to open your subscription. Please try again.");
      window.location.assign(payload.portal_url);
    } catch (error) { setBillingPortalState({ loading: false, error: billingMessage(error) }); }
  }
  const currentPlanId = subscriptionData?.plan_id || "free";
  const currentPlanName = subscriptionData?.plan?.display_name || "Free";
  const subscriptionDetails = subscriptionData?.subscription || {};
  const hasBillingPortalAccess = Boolean(subscriptionDetails.creem_customer_id || subscriptionDetails.creem_subscription_id);
  const tabs = [["login", "person", "Login & Security"], ["subscriptions", "account_balance_wallet", "Subscriptions"], ["alerts", "notifications", "Job Alerts Preference"], ["email", "mail", "Email connections"]];
  return <dialog ref={dialogRef} className="runr-settings-dialog" aria-labelledby="settings-title" onCancel={close} onClick={event => { if (event.target === event.currentTarget) close(); }}>
    <div className="runr-settings-layout">
      <nav className="runr-settings-menu" aria-label="Settings sections">
        <div>{tabs.map(([id, icon, label]) => <button key={id} type="button" aria-current={tab === id ? "page" : undefined} onClick={() => setTab(id)}><span aria-hidden="true" className="material-symbols-outlined">{icon}</span>{label}</button>)}</div>
        <div className="runr-settings-footer"><a href="https://userunr.com/privacy" target="_blank" rel="noreferrer"><span aria-hidden="true" className="material-symbols-outlined">description</span>Privacy Policy</a><button type="button" onClick={disconnect}><span aria-hidden="true" className="material-symbols-outlined">logout</span>Log Out</button></div>
      </nav>
      <section className="runr-settings-content">
        <header><h1 id="settings-title">{tabs.find(([id]) => id === tab)[2]}</h1><button aria-label="Close settings" type="button" onClick={close}><span aria-hidden="true" className="material-symbols-outlined">close</span></button></header>
        {tab === "subscriptions" ? <>
          <h2>Current Plan</h2>
          {usageLoading ? <p role="status">Loading subscription…</p> : usageError ? <p role="alert">{billingMessage(usageError, "Unable to load your subscription. Please try again.")}</p> : <div className="runr-settings-plan"><div className="runr-settings-plan-heading"><strong>{currentPlanName}</strong><Link to="/pricing" onClick={onClose}>View Detail</Link><a href="https://userunr.com/terms-and-conditions" target="_blank" rel="noreferrer">Terms and Conditions</a></div><div className="runr-settings-plan-action"><p>{currentPlanId === "free" ? "Unlock more features with Runr Sprint" : `Subscription status: ${subscriptionDetails.status || "Not available"}`}</p>{hasBillingPortalAccess ? <button type="button" disabled={billingPortalState.loading} onClick={handleManageBilling}>{billingPortalState.loading ? "Opening…" : "Manage subscription"}</button> : currentPlanId === "free" ? <Link to="/pricing" onClick={onClose}>Upgrade Now</Link> : <span>Active</span>}</div></div>}
          {billingPortalState.error ? <p role="alert">{billingPortalState.error}</p> : null}
          <div className="runr-settings-refresh"><h3>Not Seeing Your Updated Subscription?</h3><p>Payment completed? Refresh your subscription status.</p><button type="button" disabled={usageLoading} onClick={() => refreshUsage().catch(() => undefined)}>Refresh Status</button></div>
        </> : null}
        {tab === "alerts" ? <JobAlertPreferences request={request} onClose={close} /> : null}
        {tab === "email" ? <><h2>Application-status inbox sync</h2><p>Connect your inbox in Applications to recognize employer updates. This reads application-related messages; it does not send job alerts.</p><Link className="jobs-outline-button" to="/tracker" onClick={close}>Manage inbox connection</Link><h2>Outgoing job alerts</h2><p>Choose your saved search and delivery frequency in Job Alerts Preference.</p><button className="jobs-outline-button" type="button" onClick={() => setTab("alerts")}>Manage job alerts</button></> : null}
        {tab === "login" ? <section className="runr-settings-security">
          <h2>Account</h2>
          <div className="runr-settings-security-row"><div><strong>Email Address</strong><p>{clerkUser?.primaryEmailAddress?.emailAddress || settings.data?.account?.email || user?.email || ""}</p></div><button type="button" onClick={manageAccount}>Manage account</button></div>
          <h2>Security</h2>
          <div className="runr-settings-security-row"><div><strong>Password & Sign-in Methods</strong><p>Manage your password, connected accounts and account security.</p></div><button type="button" onClick={manageAccount}>Manage security</button></div>
        </section> : null}

      </section>
    </div>
  </dialog>;
}
