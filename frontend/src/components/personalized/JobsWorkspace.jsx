import "./jobDetail.css";
import CvCustomization from "../cvCustomization/CvCustomization.jsx";
import { CvTools, QualificationTags } from "../cvCustomization/CvTools.jsx";
import QuickJobFilter from "./QuickJobFilter";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { useSession } from "../../context/SessionContext";
import { markJobsPhase } from "../../lib/api";
import { logPersonalizedEvent } from "../../lib/personalizedAnalytics";
import {
  countPersonalizedJobFilters,
  buildPersonalizedJobsQuery,
  companyProfileField,
  companyProfileIsUnverified,
  filtersFromSavedSearch,
  formatJobDate,
  hasSelectedJobFunction,
  INITIAL_PERSONALIZED_JOB_FILTERS,
  toPersonalizedJobView,
  toPersonalizedJobsFilterPayload,
  unknownCompanyCharacteristics,
} from "../../lib/personalizedJobsApi";
import unverifiedCompanyTeam from "../../assets/company-enrichment-team.svg";
import { JOB_CATEGORY_OPTIONS, JOB_SORT_OPTIONS } from "../../data/jobSearchTaxonomy";
import { FILTER_GROUP_ICONS, formatFilterOption, JOB_MORE_FILTER_GROUPS } from "../../data/jobMoreFilterTaxonomy";
import { alternativeSeniority, descriptionLines, descriptionPlaceholder, employmentTypeLabel, formatPostingAge, hasRunrDescription, seniorityFromYears, jobSeniorityLabel, availabilityLabel, languageRequirementLabel } from "../../lib/jobReadingPresentation";
import AllJobFilters from "./AllJobFilters";
import CompanySearch from "./CompanySearch";
import { createPortal } from 'react-dom';
import SavedFiltersPanel from "./SavedFiltersPanel";
import EvaluationPanel from "./ProfileMatchPanel";
import AccountSetupPanel from "./AccountSetupPanel";
import { useProductGuidance } from '../ProductGuidance';
import JobConnections from "./JobConnections";
import ExternalJobImport from "./ExternalJobImport";
import { matchLabel, matchScore } from "../../lib/profileJobMatch";
import { companySummary, jobLocations, matchCoverage, salaryText, workModelLabel } from "../../lib/jobCardPresentation";
import ApplicationPreparation from "./ApplicationPreparation";
import ApplyConfirmation from './ApplyConfirmation';
import {readLetter} from '../../lib/letterExport';

const NETWORK_ITEMS = [
  ["hiring", "People hiring for this team", "Recruiters & hiring leads", "work"],
  ["alumni", "Alumni from your school", "From your saved profile", "school"],
  ["direct", "Direct contacts", "Connection data unavailable", "lock"],
  ["warm", "Warm intros", "Connection data unavailable", "lock"],
];

// Bounded upper limit for Jobs catalog reads so a hung request ends in a
// retryable failure state instead of an indefinite spinner.
const JOBS_FEED_TIMEOUT_MS = 20000;

function Icon({ children, className = "", ...props }) {
  return <span aria-hidden="true" className={["material-symbols-outlined", className].join(" ")} {...props}>{children}</span>;
}

function CompanyMark({ company, large = false, logoUrl = "", monogram = "" }) {
  const name = String(company || "?");
  const color = ["#0d628c", "#0f7c74", "#6d50c7", "#c35c35", "#2b6cae"][name.length % 5];
  return logoUrl ? <span aria-hidden="true" className={["jobs-company-mark", large ? "jobs-company-mark--large" : ""].join(" ")} style={{ "--company-color": color }}><img alt="" src={logoUrl} /></span> : <span aria-hidden="true" className={["jobs-company-mark", large ? "jobs-company-mark--large" : ""].join(" ")} style={{ "--company-color": color }}>{monogram || name.slice(0, 1).toUpperCase()}</span>;
}

function FilterPill({ icon, label, onChange, options, value }) {
  const selected = Array.isArray(value) ? value[0] || "all" : value || "all";
  const active = selected !== "all";
  return <label className={["jobs-filter-pill", active ? "is-active" : ""].join(" ")}>
    <Icon>{icon}</Icon>
    <span>{label}{active ? " (1)" : ""}</span>
    <select aria-label={label} onChange={(event) => onChange(event.target.value)} value={selected}>
      {options.map((option) => <option key={`${option.value}-${option.label}`} value={option.value}>{option.label}</option>)}
    </select>
    <Icon className="jobs-filter-pill__chevron">expand_more</Icon>
  </label>;
}

export function JobListCard({ isSaved, job, onSave, onSelect, onPrepare, selected, saving = false }) {
  const locations = jobLocations(job.location), arrangement = workModelLabel(job.workArrangement);
  const pay = salaryText(job), summary = companySummary(job), match = job.matchIntelligence || {};
  const scored = typeof match.score === "number" && Number.isFinite(match.score);
  return <article className={["jobs-list-card", "reference-job-card", selected ? "is-selected" : ""].join(" ")}>
    <button className="reference-job-card__open" onClick={onSelect} type="button" aria-label={`View ${job.title} at ${job.company}`}>
      <CompanyMark company={job.company} logoUrl={job.companyLogoUrl} monogram={job.companyMonogram} large />
      <div className="reference-job-card__summary"><div className="reference-job-card__eyebrow"><span>{job.company}</span>{formatPostingAge(job.publishedAt) ? <time className="reference-age">{formatPostingAge(job.publishedAt)}</time> : null}</div><h2>{job.title}</h2>{summary ? <p className="reference-company-summary">{summary}</p> : null}
      <div className="reference-job-card__facts">{locations.length ? <span title={locations.join("; ")}><Icon>location_on</Icon>{locations[0]}{locations.length > 1 ? ` +${locations.length - 1} more` : ""}</span> : null}{employmentTypeLabel(job.employmentType) ? <span><Icon>schedule</Icon>{employmentTypeLabel(job.employmentType)}</span> : null}{arrangement ? <span><Icon>home_work</Icon>{arrangement}</span> : null}{jobSeniorityLabel(job) ? <span><Icon>stairs</Icon>{jobSeniorityLabel(job)}</span> : null}{pay ? <span><Icon>payments</Icon>{pay}</span> : null}</div></div>
      <div className={`reference-match ${scored ? "" : "reference-match--pending"}`}><strong>{scored ? matchScore(match.score) : "—"}</strong><span>{matchLabel(match)}</span>{matchCoverage(match) ? <small>{matchCoverage(match)}</small> : null}</div>
    </button>
    <footer className="reference-job-card__footer"><div>{job.applicantLabel !== "Unknown" ? <span>{job.applicantLabel}</span> : null}{job.availability?.state === "deleted" ? <span className="reference-unavailable">Deleted at source</span> : job.availability?.state !== "active" ? <span title="The employer's current availability has not been verified">Availability unverified</span> : null}</div><div><button aria-label={isSaved ? `Unsave ${job.title}` : `Save ${job.title}`} aria-pressed={isSaved} className="reference-save" disabled={saving} onClick={() => onSave(job)} type="button"><Icon>{isSaved ? "favorite" : "favorite_border"}</Icon></button><button className="jobs-outline-button" onClick={onSelect} type="button">Why this match?</button><button className="jobs-primary-button" onClick={onPrepare} type="button">Prepare application<Icon>arrow_forward</Icon></button></div></footer>
  </article>;
}

function InfoRow({ icon, label, children }) {
  return <div className="jobs-info-row"><Icon>{icon}</Icon><div><strong>{label}</strong><span>{children}</span></div></div>;
}

function NetworkCard({ icon, onClick, subtitle, title, tone }) {
  return <button className={["jobs-network-card", tone ? `jobs-network-card--${tone}` : "", "is-locked"].join(" ")} onClick={onClick} type="button">
    <span className="jobs-network-card__badge"><Icon>{icon}</Icon></span>
    <strong>{title}</strong>
    <span>{subtitle}</span>
    <em>Manage network <Icon>arrow_forward</Icon></em>
  </button>;
}

function ReferralSection({ onOpenNetwork }) {
  return <section className="jobs-section jobs-referral-section">
    <div className="jobs-section__heading"><div><h3>Get referred to this company</h3><p>See people who can refer or advise you</p></div><button className="jobs-text-link" onClick={() => onOpenNetwork("hiring")} type="button">Manage network <Icon>arrow_forward</Icon></button></div>
    <div className="jobs-network-grid">{NETWORK_ITEMS.map(([key, title, subtitle, icon], index) => <NetworkCard icon={icon} key={key} onClick={() => onOpenNetwork(key)} subtitle={subtitle} title={title} tone={index === 0 ? "purple" : index === 1 ? "blue" : ""} />)}</div>
  </section>;
}

function intelligenceValues(value) {
  if (Array.isArray(value)) return value;
  if (value && typeof value === "object") return Object.values(value);
  return value ? [value] : [];
}

function IntelligenceList({ empty = "Unknown", items, evidence = false }) {
  const values = intelligenceValues(items).map((item) => {
    if (!evidence || !item || typeof item !== "object") return String(item);
    return `${item.requirement || "Requirement"}: ${item.evidence || item.reason || "Evidence unavailable"}`;
  }).filter(Boolean);
  return values.length ? <ul className="jobs-intelligence-list">{values.map((value, index) => <li key={`${value}-${index}`}>{value}</li>)}</ul> : <p className="jobs-unknown-value">{empty}</p>;
}

function RunrSummary({ job }) {
  const summary = job.runrSummary || {};
  return <section className="jobs-section jobs-runr-summary">
    <div className="jobs-section__heading"><div><h3>Runr Summary</h3><p>Generated from this job-description version; employer text is preserved separately.</p></div><span className="jobs-data-badge">Generated Â· Free</span></div>
    <p className="jobs-summary-overview">{summary.overview || (job.descriptionIntelligence?.state === "pending" ? "Pending precompute" : "Unknown")}</p>
    <div className="jobs-summary-grid">
      <div><strong>Main responsibilities</strong><IntelligenceList items={summary.main_responsibilities} /></div>
      <div><strong>Essential requirements</strong><IntelligenceList items={summary.essential_requirements} /></div>
      <div><strong>Preferred qualifications</strong><IntelligenceList items={summary.preferred_qualifications} /></div>
      <div><strong>Important application details</strong><IntelligenceList items={summary.important_application_details} /></div>
    </div>
  </section>;
}

function CompetitionPanel({ job }) {
  const intelligence = job.applicantIntelligence || {};
  const pro = intelligence.pro || null;
  const change = pro?.change;
  const changeLabel = change?.state === "available" && Number.isFinite(Number(change.delta))
    ? `${Number(change.delta) >= 0 ? "+" : ""}${change.delta} applicants since first observation`
    : "Trend unknown until two exact observations are available.";
  return <section className="jobs-section jobs-competition-panel">
    <div className="jobs-section__heading"><div><h3>Applicant competition</h3><p>Only explicitly reported applicant counts are shown.</p></div><span className="jobs-data-badge">{pro ? "Sprint" : "Verified"}</span></div>
    <div className="jobs-summary-grid">
      <div><strong>Latest applicants</strong><span>{job.applicantLabel}</span></div>
      <div><strong>Freshness</strong><span>{job.applicantFreshness === "unknown" ? "Unknown" : job.applicantFreshness}</span></div>
      <div><strong>Apply method</strong><span>{job.applicantApplyMethod === "direct_apply" ? "Direct Apply" : job.applicantApplyMethod}</span></div>
      <div><strong>Change over time</strong><span>{pro ? changeLabel : "Detailed trend available in Runr Sprint."}</span></div>
    </div>
  </section>;
}

function ImproveResumeReview({ job, result, onClose, onCustomize }) {
  const match = job.matchIntelligence || {};
  const evidence = result?.evidence || {};
  const value = (key) => evidence[key] ?? match[key];
  return <div className="jobs-modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}><section aria-labelledby="improve-resume-title" aria-modal="true" className="jobs-improve-modal" role="dialog">
    <header><div><p className="jobs-eyebrow">Evidence review</p><h2 id="improve-resume-title">Analyze your fit</h2></div><button aria-label="Close evidence review" className="jobs-modal-close" onClick={onClose} type="button"><Icon>close</Icon></button></header>
    <p>Review what your current profile supports before making any change. Never claim experience you cannot verify.</p>
    <div className="jobs-intelligence-grid">{[["Matched keywords", "matched_keywords"], ["Missing keywords", "missing_keywords"], ["Matched requirements", "matched_requirements"], ["Unproven requirements", "unproven_requirements"], ["Apparent non-matches", "apparent_non_matches"], ["Matched evidence", "matched_evidence"], ["Missing evidence", "missing_evidence"]].map(([label, key]) => <div className="jobs-intelligence-card" key={key}><strong>{label}</strong><IntelligenceList evidence={key === "matched_evidence" || key === "missing_evidence"} items={value(key)} /></div>)}</div>
    <p>Matching uses your saved profile. Tailoring a resume does not change your profile match.</p>
    <footer><button className="jobs-outline-button" onClick={onClose} type="button">Close review</button><button className="jobs-primary-button" onClick={onCustomize} type="button">Customize CV</button></footer>
  </section></div>;
}

function ReadableJob({ job, company, detailsLoaded, detailError, onPrepare, onHide, onReport, onImprove, confirmations, onConfirmations, connections }) {
  const [detailTab, setDetailTab] = useState('overview');
  const [shareMessage, setShareMessage] = useState('');
  useEffect(() => { if (!shareMessage) return undefined; const timer = setTimeout(() => setShareMessage(''), 3000); return () => clearTimeout(timer); }, [shareMessage]);
  const summary = job.runrSummary || {};
  const structured = job.structuredDescription || {};
  const extracted = (name) => structured[name]?.value;
  const present = (value) => value && String(value).toLowerCase() !== "unknown" ? value : null;
    const yearsMin = job.experienceYearsVerified ? job.requiredExperienceYears : extracted("experience_years_min") ?? job.requiredExperienceYears;
  const yearsMax = extracted("experience_years_max");
  const years = typeof yearsMin === "number" ? (typeof yearsMax === "number" ? `${yearsMin}â€“${yearsMax} years experience` : `${yearsMin}+ years experience`) : (typeof yearsMax === "number" ? `Up to ${yearsMax} years experience` : null);
  const salary = extracted("salary");
  const salaryAmounts = salary && typeof salary === "object" ? [salary.min, salary.max].filter((value) => typeof value === "number").map((value) => new Intl.NumberFormat("en-US").format(value)).join("â€“") : "";
  const salaryText = salaryAmounts && salary?.currency && salary?.period ? `${salaryAmounts} ${salary.currency}/${salary.period}` : null;
  const arrangementLabel = (value) => ({ onsite: "On-site", on_site: "On-site", in_person: "On-site", hybrid: "Hybrid", remote: "Remote" })[String(value || "").toLowerCase()] || null;
    const seniorityLabel = (value) => ({ intern: "Intern", entry: "Entry level", mid: "Mid level", senior: "Senior", lead: "Lead", director: "Director", executive: "Executive" })[String(value || "").toLowerCase()] || null;
  const scrapedSalary = present(job.salaryLabel) && job.salary?.period ? `${job.salaryLabel}/${job.salary.period}` : null;
  const employment = employmentTypeLabel(present(job.employmentType), extracted("employment_type"), job.title);
    const extractedLevels = (job.experienceLevels || []).map(seniorityLabel).filter(Boolean).join(", ");
    const seniority = jobSeniorityLabel(job) || extractedLevels || seniorityFromYears(yearsMin) || alternativeSeniority(summary.required_qualifications, structured.source_passages) || seniorityLabel(extracted("seniority"));
    const facts = [
    ["location_on", jobLocations(job.location).length ? <span className="job-detail-location" title={jobLocations(job.location).join('; ')}>{jobLocations(job.location)[0]}{jobLocations(job.location).length > 1 ? <small>+{jobLocations(job.location).length - 1} more</small> : null}</span> : extracted("location")],
    ["alarm", employment, "jobs-reading__fact--stacked"],
    ["home_work", workModelLabel(job.workArrangement) || arrangementLabel(extracted("work_arrangement"))],
    ["crown", seniority, "jobs-reading__fact--stacked"],
    ["payments", scrapedSalary || salaryText],
    ["calendar_month", years],
    ...(job.availability?.state === "deleted" ? [["info", availabilityLabel(job.availability), "jobs-availability-tag"]] : []),
    ["category", job.jobClassification?.function ? `Function: ${job.jobClassification.function}` : null],
    ...(job.languageRequirements || []).map((item, index) => [`language-${index}`, languageRequirementLabel(item), "jobs-reading__fact--stacked"]),
    ...(job.jobFunctions || []).map((role, index) => [`function-${index}`, `Role: ${role}`]),
    ];
  const placeholder = descriptionPlaceholder(job, detailsLoaded, detailError);
  const available = hasRunrDescription(job);
  const itemsFor = (key) => Array.isArray(summary[key]) ? summary[key].filter((item) => typeof (typeof item === "string" ? item : item?.text) === "string" && (typeof item === "string" ? item : item.text).trim()) : [];
  const responsibilities = itemsFor("responsibilities");
  const required = itemsFor("required_qualifications");
  const preferred = itemsFor("preferred_qualifications");
  const benefits = itemsFor("benefits");
  const applicationDetails = itemsFor("application_details");
  const list = (items) => <ul className="jobs-reading__list">{descriptionLines(items).map((line, index) => <li key={index}>{line}</li>)}</ul>;
  const companyDescription = company?.profile?.fields?.description?.state === "known" ? company.profile.fields.description.value : "";
  const postingAge = formatPostingAge(job.publishedAt);
  return <article className="jobs-reading">{shareMessage ? createPortal(<div role="status" className="job-detail-toast"><Icon>check_circle</Icon>{shareMessage}</div>, document.body) : null}<nav className="job-reference-tabs" aria-label="Job details"><div><button type="button" className={detailTab === "overview" ? "is-active" : ""} onClick={event => { setDetailTab("overview"); event.currentTarget.closest('article').querySelector('.jobs-reading__header').scrollIntoView({behavior:'smooth',block:'start'}); }}>Overview</button><button type="button" className={detailTab === "company" ? "is-active" : ""} onClick={event => { setDetailTab("company"); event.currentTarget.closest('article').querySelector('.jobs-reading__company').scrollIntoView({behavior:'smooth',block:'start'}); }}>Company</button></div><div><button type="button" onClick={async () => { try { await navigator.clipboard.writeText(window.location.href); setShareMessage('Success! Link copied to clipboard.'); } catch { setShareMessage('Copy this link: ' + window.location.href); } }}><Icon>share</Icon>Share</button><button type="button" onClick={onReport}><Icon>flag</Icon>Report Issue</button>{job.viewJobUrl ? <a href={job.viewJobUrl} target="_blank" rel="noopener noreferrer"><Icon>description</Icon>Original Job Post</a> : null}</div></nav><aside className="jobs-reading__match"><EvaluationPanel job={job} /></aside>
    <header className="jobs-reading__header"><div className="jobs-reading__employer"><CompanyMark company={job.company} large logoUrl={job.companyLogoUrl} monogram={job.companyMonogram} /><span><strong>{job.company}</strong>{postingAge ? <small>{postingAge}</small> : null}</span></div><h1>{job.title}</h1><div className="jobs-reading__facts">{facts.filter(([, value]) => value && value !== "Unknown").map(([icon, value, className]) => <span className={[className, `job-fact-${icon}`].filter(Boolean).join(" ")} key={icon}><Icon>{icon.startsWith("language-") ? "language" : icon.startsWith("function-") ? "work" : icon}</Icon>{value}</span>)}</div></header>
    {available ? <>
      {summary.overview ? <section className="jobs-reading__section" id="job-overview"><p>{summary.overview}</p></section> : null}
      {connections}
      {responsibilities.length > 0 ? <section className="jobs-reading__section" id="job-responsibilities"><h2><Icon>checklist</Icon>Responsibilities</h2>{list(responsibilities)}</section> : null}
      {required.length || preferred.length ? <section className="jobs-reading__section" id="job-qualifications"><h2><Icon>target</Icon>Qualification</h2><QualificationTags job={job} confirmations={confirmations} onChange={onConfirmations} />{required.length ? <div className="jobs-reading__qualification"><h3>Required</h3>{list(required)}</div> : null}{preferred.length ? <div className="jobs-reading__qualification"><h3>Preferred</h3>{list(preferred)}</div> : null}</section> : null}
      {benefits.length ? <section className="jobs-reading__section" id="job-benefits"><h2><Icon>redeem</Icon>Benefits</h2>{list(benefits)}</section> : null}
      {applicationDetails.length ? <section className="jobs-reading__section" id="job-application-details"><h2><Icon>assignment</Icon>Application details</h2>{list(applicationDetails)}</section> : null}
    </> : <section className="jobs-reading__section jobs-reading__pending" role="status"><Icon>hourglass_top</Icon><div><h2>{placeholder.title}</h2><p>{placeholder.text}</p></div></section>}
    {!available ? connections : null}
    <section className="jobs-reading__section jobs-reading__company"><h2><Icon>business</Icon>Company</h2><div><CompanyMark company={job.company} large logoUrl={job.companyLogoUrl} monogram={job.companyMonogram} /><span><strong>{company?.name || job.company}</strong>{companyDescription ? <p>{companyDescription}</p> : null}</span></div><div className="job-detail-company-facts">{[['calendar_month','founded_year','Founded in '],['location_on','headquarters',''],['group','company_size',''],['language','website','']].map(([icon,key,prefix]) => { const value = companyProfileField(company?.profile,key,'').value; return value ? <span key={key}><Icon>{icon}</Icon>{key === 'website' && /^https?:/.test(value) ? <a href={value} target="_blank" rel="noopener noreferrer">{value}</a> : prefix + value}</span> : null; })}</div>{companyProfileField(company?.profile,'funding_stage','').value || companyProfileField(company?.profile,'total_funding','').value ? <div className="job-detail-funding"><h3>Funding</h3>{['funding_stage','total_funding','funding_year'].map(key => { const value = companyProfileField(company?.profile,key,'').value; return value ? <p key={key}>{key.replaceAll('_',' ')}: {value}</p> : null; })}</div> : null}</section>
  </article>;
}

function DrawerFilterControl({ filter, value, onChange }) {
  const options = filter.options || [];
  if (filter.type === "boolean") return <label className="jobs-drawer-switch"><input checked={Boolean(value)} onChange={(event) => onChange(event.target.checked)} type="checkbox" /><span aria-hidden="true" /><em>{value ? "On" : "Off"}</em></label>;
  if (["single_select", "multi_select", "taxonomy", "currency", "tri_state"].includes(filter.type)) {
    const selectOptions = filter.type === "tri_state" && !options.length ? ["yes", "no", "unknown"] : options;
    return <select aria-label={filter.label} onChange={(event) => onChange(event.target.value)} value={value ?? ""}><option value="">Any</option>{selectOptions.map((option) => <option key={option} value={option}>{formatFilterOption(option)}</option>)}</select>;
  }
  const inputType = filter.type === "date" ? "date" : ["money", "number", "percentage", "year"].includes(filter.type) ? "number" : "text";
  return <input aria-label={filter.label} onChange={(event) => onChange(event.target.value)} placeholder={inputType === "text" ? `Add ${filter.label.toLowerCase()}` : "Any"} type={inputType} value={value ?? ""} />;
}

const FILTER_CAPABILITY_BY_KEY = {
  posting_age: "posting_recency", posted_at: false, application_deadline: false, sort_by: true, exclude_expired: false,
  simple_application: false, exclude_applied: false, exclude_saved: false, cover_letter_required: false, referral_available: false, recruiter_contact_available: false, applicant_count_max: false, apply_method: false,
  salary_min: "salary", salary_max: "salary", salary_currency: false, salary_period: false, salary_disclosed: false, compensation_types: false,
  language: "language", languages: false,
  work_authorization: "work_authorization", work_authorization_required: false, citizenship_required: false,
  sponsorship: "sponsorship", visa_sponsorship: false, h1b_sponsorship: false,
  industry: "industry", company_size: "company_size", company_stage: "company_stage", funding_stage: "funding_stage",
  company_include: false, company_exclude: "hidden_companies", company_type: false, founded_year_min: "founded_year", headquarters_location: false,
  funding_min: "funding_range", funding_max: "funding_range", funding_year_min: "funding_year", funding_year_max: "funding_year", education: "education", preferred_major: "preferred_major", degree_requirement: false, fields_of_study: false, certifications: false, professional_license: false,
  security_clearance: "security_clearance", lifting_requirement: "lifting_requirement",
  remote_scope: false, travel_percent_max: false, relocation_assistance: false, workplace_type: false,
  keywords_include: false, keywords_exclude: false, skills_include: false, skills_exclude: false, years_experience_min: false, years_experience_max: false, management_role: false,
  benefits: false, verified_posting: false, has_company_profile: false, has_closing_date: false, source_type: false,
};

function FilterDrawer({ capabilities = {}, filters, onChange, onClear, onClose, onApply }) {
  const [query, setQuery] = useState("");
  const normalized = query.trim().toLowerCase();
  const supports = (filter) => {
    const capability = FILTER_CAPABILITY_BY_KEY[filter.key];
    if (capability === false) return false;
    return !capability || !Object.keys(capabilities).length || capabilities[capability] !== false;
  };
  return <div className="jobs-filter-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <aside aria-label="More filters" aria-modal="true" className="jobs-filter-drawer" role="dialog">
      <header className="jobs-filter-drawer__header"><div><p className="jobs-eyebrow">Job search</p><h2>More filters</h2><p>Every control maps to a stable backend key.</p></div><button aria-label="Close filters" className="jobs-modal-close" onClick={onClose} type="button"><Icon>close</Icon></button></header>
      <div className="jobs-filter-drawer__body">
        <label className="jobs-drawer-search"><Icon>search</Icon><input aria-label="Search filter keys" onChange={(event) => setQuery(event.target.value)} placeholder="Find a filter or backend key" value={query} /></label>
        <div className="jobs-filter-groups">{JOB_MORE_FILTER_GROUPS.map((group) => {
          const visibleFilters = group.filters.filter((filter) => supports(filter) && (!normalized || [filter.key, filter.label, ...(filter.options || []), ...(filter.aliases || [])].join(" ").toLowerCase().includes(normalized)));
          if (!visibleFilters.length) return null;
          return <section className="jobs-filter-group" key={group.group}><header><span className="jobs-filter-group__icon"><Icon>{FILTER_GROUP_ICONS[group.group] || "tune"}</Icon></span><div><h3>{group.label}</h3><small>{group.filters.length} backend key{group.filters.length === 1 ? "" : "s"}</small></div></header><div className="jobs-filter-list">{visibleFilters.map((filter) => <div className="jobs-drawer-filter" key={filter.key}><div><strong>{filter.label}</strong><code>{filter.key}</code></div><DrawerFilterControl filter={filter} onChange={(value) => onChange(filter.key, value)} value={filters[filter.key]} /></div>)}</div></section>;
        })}</div>
        {!JOB_MORE_FILTER_GROUPS.some((group) => group.filters.some((filter) => supports(filter) && (!normalized || [filter.key, filter.label, ...(filter.options || []), ...(filter.aliases || [])].join(" ").toLowerCase().includes(normalized)))) ? <div className="jobs-filter-empty"><Icon>search_off</Icon><strong>No supported filter keys found</strong><span>This catalog has no verified data for that filter yet.</span></div> : null}
      </div>
      <footer className="jobs-filter-drawer__footer"><button className="jobs-outline-button" onClick={onClear} type="button">Clear all</button><button className="jobs-primary-button" onClick={onApply} type="button">Show results</button></footer>
    </aside>
  </div>;
}

function ReportDialog({ onClose, onSubmit }) {
  const [reason, setReason] = useState('');
  const dialogRef = useRef(null);
  useEffect(() => {
    const opener = document.activeElement;
    dialogRef.current?.focus();
    const keyboard = event => {
      if (event.key === 'Escape') onClose();
      if (event.key === 'Tab') {
        const controls = [...dialogRef.current.querySelectorAll('button:not(:disabled),input')];
        const first=controls[0],last=controls.at(-1);
        if(event.shiftKey && (document.activeElement===first || document.activeElement===dialogRef.current)){event.preventDefault();last?.focus();}
        else if(!event.shiftKey && document.activeElement===last){event.preventDefault();first?.focus();}
      }
    };
    document.addEventListener('keydown',keyboard);
    return () => { document.removeEventListener('keydown',keyboard); opener?.focus(); };
  }, [onClose]);
  return <div className="jobs-modal-backdrop" onMouseDown={event => { if(event.target===event.currentTarget)onClose(); }}><section ref={dialogRef} tabIndex={-1} aria-labelledby="report-job-title" aria-modal="true" className="jobs-report-modal job-reference-report" role="dialog"><header><h2 id="report-job-title">Tell us a little more</h2><button aria-label="Close report dialog" className="jobs-modal-close" onClick={onClose} type="button"><Icon>close</Icon></button></header><fieldset><legend className="sr-only">Reason for reporting this job</legend>{[
    ['scam','I think it\u0027s a scam or a fake job'],['offensive','I think it\u0027s discriminatory or offensive'],['incorrect_company','Incorrect company info or job details'],['incorrect_posting_date','The posting date is incorrect'],['unavailable','This job is no longer available'],['incorrect_location','This job is not in the U.S'],
  ].map(([value,label]) => <label key={value}><input type="radio" name="report-reason" value={value} checked={reason===value} onChange={() => setReason(value)}/><span>{label}</span></label>)}</fieldset><footer><button className="jobs-outline-button" onClick={onClose} type="button">Cancel</button><button className="jobs-primary-button" disabled={!reason} onClick={() => onSubmit(reason)} type="button">Submit</button></footer></section></div>;
}

function useIsMobile() {
  const [isMobile, setIsMobile] = useState(() => typeof window !== "undefined" && window.matchMedia("(max-width: 800px)").matches);
  useEffect(() => {
    const media = window.matchMedia("(max-width: 800px)");
    const update = () => setIsMobile(media.matches);
    update();
    media.addEventListener?.("change", update);
    return () => media.removeEventListener?.("change", update);
  }, []);
  return isMobile;
}

export default function JobsWorkspace({ initialJobId = "", external = false }) {
  const { openGuidance, hasSeen } = useProductGuidance();
  const [headerSearchTarget, setHeaderSearchTarget] = useState(null);
  useLayoutEffect(() => {
    setHeaderSearchTarget(external ? null : document.getElementById('runr-header-search'));
  }, [external]);
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();
  const { isConnected, request, user } = useSession();
  const routeJobId = initialJobId || searchParams.get("job") || "";
  const isMobile = useIsMobile();
  const [filters, setFilters] = useState(() => location.state?.jobFilters || INITIAL_PERSONALIZED_JOB_FILTERS);
  const canSearch = external || hasSelectedJobFunction(filters) || Boolean(filters.companyId);
  const jobsPath = external ? "/external-jobs" : "/jobs";
  const [feed, setFeed] = useState(null);
  const [detailJob, setDetailJob] = useState(null);
  const [detailError, setDetailError] = useState("");
  const [selectedJobId, setSelectedJobId] = useState(routeJobId);
  const [feedError, setFeedError] = useState("");
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [saveFilterOnOpen, setSaveFilterOnOpen] = useState(false);
  const [editingFilterSet, setEditingFilterSet] = useState(null);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [filterSection, setFilterSection] = useState("Basic Job Criteria");
  const [savedFilterSets, setSavedFilterSets] = useState([]);
  const [showFilterSets, setShowFilterSets] = useState(true);
  const [activeFilterSetId, setActiveFilterSetId] = useState("");
  const [filterSetsBusy, setFilterSetsBusy] = useState(false);
  const [filterSetsError, setFilterSetsError] = useState("");
  const [filtersReady, setFiltersReady] = useState(false);
  const filtersTouchedRef = useRef(false);
  const filterOwnerRef = useRef(user?.user_id);
  const [reportOpen, setReportOpen] = useState(false);
  const [improveOpen, setImproveOpen] = useState(false);
  const [cvOpen, setCvOpen] = useState(false);
  const [cvAssetId, setCvAssetId] = useState(searchParams.get("cv") || "");
  const [cvConfirmations, setCvConfirmations] = useState({});
  const cvOwnerKey = `${user?.user_id || ""}:${routeJobId || ""}`;
  const [improveResult, setImproveResult] = useState(null);
  const [preparing, setPreparing] = useState(searchParams.get("prepare") === "1" && (searchParams.get("task") || "resume") !== "resume");
  const [preparationTask, setPreparationTask] = useState("resume");
  const [confirmApply, setConfirmApply] = useState(false);
  useEffect(() => { setPreparing(searchParams.get("prepare") === "1" && (searchParams.get("task") || "resume") !== "resume"); setPreparationTask(searchParams.get("task") || "resume"); setCvAssetId(searchParams.get("cv") || ""); setCvOpen(searchParams.get("customize") === "1" || (searchParams.get("prepare") === "1" && (searchParams.get("task") || "resume") === "resume")); if (searchParams.get("customize") === "1") setPreparing(false); }, [routeJobId, searchParams]);
  const [feedback, setFeedback] = useState("");
  const [busyAction, setBusyAction] = useState("");
  const [feedAttempt, setFeedAttempt] = useState(0);
  const listBodyRef = useRef(null);
  const listScrollTopRef = useRef(0);
  const loadMoreSentinelRef = useRef(null);
  const loadingMoreRef = useRef(false);
  const relevantJobEventRef = useRef("");
  const initialFeedRef = useRef(true);
  const skipNextFeedRef = useRef(false);
  const usefulRenderMarkedRef = useRef(false);
  const feedRequestMsRef = useRef(null);
  const loadMoreAbortRef = useRef(null);
  const fetchedDetailIdRef = useRef("");
  const interactiveMarkedRef = useRef(false);

  useEffect(() => {
    markJobsPhase("route-mounted", { mode: "cold" });
  }, []);

  useEffect(() => {
    if (!isConnected) return;
    if (external) { setFiltersReady(true); return; }
    let active = true;
    if (filterOwnerRef.current !== user?.user_id) {
      filterOwnerRef.current = user?.user_id;
      filtersTouchedRef.current = false;
      setFilters(INITIAL_PERSONALIZED_JOB_FILTERS);
      setFeed(null);
      setSavedFilterSets([]);
      setActiveFilterSetId("");
    }
    setFilterSetsError("");
    setFiltersReady(false);
    Promise.all([
      request("/personalized-jobs/filter-sets", { timeoutMs: 10000 }),
      request("/personalized-jobs/saved-search", { timeoutMs: 10000 }),
    ]).then(([result, saved]) => {
      if (!active) return;
      setSavedFilterSets(result.filter_sets || []);
      setActiveFilterSetId(saved.active_filter_set_id || "");
      if (!filtersTouchedRef.current && !location.state?.jobFilters && saved.filters && Object.keys(saved.filters).length) setFilters(filtersFromSavedSearch(saved));
    }).catch(() => {
      if (active) setFilterSetsError("Unable to load saved filters. Reload to try again.");
    }).finally(() => { if (active) setFiltersReady(true); });
    return () => { active = false; };
  }, [external, isConnected, request, user?.user_id]);

  const rawJobs = Array.isArray(feed?.jobs) ? feed.jobs : [];
  const jobs = useMemo(() => rawJobs.map(toPersonalizedJobView), [rawJobs]);
  const cardJob = rawJobs.find((job) => String(job.canonical_job_id || job.posting_id) === String(selectedJobId));
  const detailsLoaded = Boolean(detailJob && String(detailJob.canonical_job_id || detailJob.posting_id) === String(selectedJobId));
  const selectedRawJob = detailsLoaded ? {
    ...cardJob,
    ...detailJob,
    company_detail: {
      ...cardJob?.company_detail,
      ...detailJob.company_detail,
      profile: {
        ...cardJob?.company_profile,
        ...detailJob.company_profile,
        ...detailJob.company_detail?.profile,
        logo_url: detailJob.company_detail?.profile?.logo_url || cardJob?.company_profile?.logo_url,
      },
    },
    company_profile: detailJob.company_profile?.logo_url || detailJob.company_detail?.profile?.logo_url
      ? (detailJob.company_profile || detailJob.company_detail.profile) : cardJob?.company_profile,
    apply_url: detailJob.apply_url || cardJob?.apply_url,
    direct_apply_url: detailJob.direct_apply_url || cardJob?.direct_apply_url,
  } : cardJob;
  const selectedJob = routeJobId && selectedRawJob ? toPersonalizedJobView(selectedRawJob) : null;
  const personalizedDataMode = selectedJob?.dataMode || feed?.data_mode || "real";
  const activeFilterCount = countPersonalizedJobFilters(filters);
  const showMobileList = isMobile && !routeJobId;

  useEffect(() => {
    setSelectedJobId(routeJobId);
    setDetailJob(null);
    fetchedDetailIdRef.current = "";
  }, [routeJobId]);

  useEffect(() => {
    setPreparing(searchParams.get("prepare") === "1" && (searchParams.get("task") || "resume") !== "resume");
  }, [searchParams]);

  useLayoutEffect(() => {
    const list = listBodyRef.current;
    if (!routeJobId && list) list.scrollTop = listScrollTopRef.current;
    return () => {
      if (list) listScrollTopRef.current = list.scrollTop;
    };
  }, [routeJobId]);

  useEffect(() => {
    if (!isConnected || !filtersReady) return undefined;
    if (!canSearch) {
      loadMoreAbortRef.current?.abort();
      loadingMoreRef.current = false;
      setLoadingMore(false);
      setLoading(false);
      setFeed(null);
      setFeedError("");
      if (!routeJobId) {
        setDetailJob(null);
        setSelectedJobId("");
      }
      return undefined;
    }
    if (skipNextFeedRef.current) {
      skipNextFeedRef.current = false;
      return undefined;
    }
    let active = true;
    const isInitialFeed = initialFeedRef.current;
    initialFeedRef.current = false;
    // The first feed request fires immediately after the route connects;
    // later filter edits stay debounced so rapid typing does not fan out.
    const feedMode = isInitialFeed ? "cold" : "warm";
    const requestStartedAt = typeof performance !== "undefined" && typeof performance.now === "function" ? performance.now() : null;
    markJobsPhase("feed-request-start", { mode: feedMode });
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    const runFeedRequest = async () => {
      // An already usable feed stays visible while a refresh is in flight;
      // only an initial load renders without content.
      setLoading(true);
      setFeedError("");
      try {
        const query = buildPersonalizedJobsQuery(filters, { limit: 25, view: "cards" });
        const payload = await request(external ? "/personalized-jobs/external" : `/personalized-jobs?${query}`, { signal: controller?.signal, timeoutMs: JOBS_FEED_TIMEOUT_MS });
        if (active) {
          const durationMs = requestStartedAt === null ? null : Math.round(performance.now() - requestStartedAt);
          feedRequestMsRef.current = durationMs;
          markJobsPhase("feed-request-end", { mode: feedMode, durationMs, serverMs: payload?.timings?.total_ms ?? null });
          setFeed(payload || { jobs: [], total: 0 });
          logPersonalizedEvent("jobs_feed_viewed", {
            route: "/jobs",
            jobCount: Array.isArray(payload?.jobs) ? payload.jobs.length : 0,
            filterCount: countPersonalizedJobFilters(filters),
            dataMode: payload?.data_mode || "real",
          });
          if (isInitialFeed && payload?.filters) {
            skipNextFeedRef.current = true;
            setFilters((current) => {
              const restored = filtersFromSavedSearch({ filters: payload.filters });
              return { ...current, ...restored, companyLabel: restored.companyId && restored.companyId === current.companyId ? current.companyLabel : restored.companyLabel };
            });
          }
        }
      } catch (error) {
        if (active) {
          markJobsPhase("feed-request-end", { mode: feedMode, durationMs: requestStartedAt === null ? null : Math.round(performance.now() - requestStartedAt), outcome: "failed" });
          // A timed-out request must end in a retryable failure state, never
          // an indefinite spinner.
          setFeedError(error?.message || "Unable to load the shared jobs catalog.");
        }
      } finally {
        if (active) setLoading(false);
      }
    };
    const timer = isInitialFeed ? null : window.setTimeout(runFeedRequest, 150);
    if (timer === null) {
      void runFeedRequest();
    }
    return () => { active = false; if (timer) window.clearTimeout(timer); controller?.abort(); };
  // Opening or closing a posting retains this feed and must not query it again.
  }, [external, feedAttempt, filters, canSearch, filtersReady, isConnected, request]);

  function retryFeed() {
    setFeedAttempt((attempt) => attempt + 1);
  }

  useEffect(() => {
    if (!isConnected || !selectedJobId) return undefined;
    const listJob = rawJobs.find((job) => String(job.canonical_job_id || job.posting_id) === String(selectedJobId));
    if (!routeJobId && !listJob) return undefined;
    // Skip a duplicate detail request when this job was already fetched on
    // this page; a failed fetch clears the marker so a later trigger retries.
    const detailKey = String(selectedJobId);
    if (fetchedDetailIdRef.current === detailKey) return undefined;
    fetchedDetailIdRef.current = detailKey;
    setDetailError("");
    let active = true;
    let settled = false;
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    request(`/personalized-jobs/${encodeURIComponent(selectedJobId)}`, { signal: controller?.signal, timeoutMs: JOBS_FEED_TIMEOUT_MS })
      .then((payload) => {
        settled = true;
        if (active) {
          setDetailJob(payload);
          setFeedError("");
          const eventJobId = String(payload?.canonical_job_id || payload?.posting_id || selectedJobId || "").trim();
          if (eventJobId && relevantJobEventRef.current !== eventJobId) {
            relevantJobEventRef.current = eventJobId;
            logPersonalizedEvent("job_relevant_viewed", { route: "/jobs", jobId: eventJobId, dataMode: payload?.data_mode || "real" });
          }
        }
      })
      .catch((error) => {
        settled = true;
        if (active) {
          fetchedDetailIdRef.current = "";
          setDetailError(error?.message || "Job details could not be loaded.");
          setFeedError(error?.message || "This job is not available in the shared catalog.");
        }
      });
    return () => {
      active = false;
      controller?.abort();
      // An aborted, never-settled fetch must stay retryable on the next
      // trigger instead of being swallowed by the dedupe marker.
      if (!settled && fetchedDetailIdRef.current === detailKey) {
        fetchedDetailIdRef.current = "";
      }
    };
  }, [isConnected, rawJobs, request, routeJobId, selectedJobId]);

  // First useful Jobs render: a verified card page, a truthful empty state,
  // or a retryable failure state. Document `load` is not useful readiness.
  useEffect(() => {
    if (usefulRenderMarkedRef.current) return undefined;
    const usefulState = feedError ? "error" : loading ? "" : jobs.length ? "cards" : "empty";
    if (!usefulState) return undefined;
    usefulRenderMarkedRef.current = true;
    markJobsPhase("useful-render", { mode: "cold", state: usefulState, feedRequestMs: feedRequestMsRef.current });
    if (typeof window !== "undefined" && typeof window.requestIdleCallback === "function") {
      window.requestIdleCallback(() => {
        if (!interactiveMarkedRef.current) {
          interactiveMarkedRef.current = true;
          markJobsPhase("interactive");
        }
      }, { timeout: 3000 });
    } else {
      const timeoutId = window.setTimeout(() => {
        if (!interactiveMarkedRef.current) {
          interactiveMarkedRef.current = true;
          markJobsPhase("interactive");
        }
      }, 0);
      return () => window.clearTimeout(timeoutId);
    }
    return undefined;
  }, [feedError, jobs.length, loading]);

  function updateFilter(name, value) {
    filtersTouchedRef.current = true;
    loadMoreAbortRef.current?.abort();
    setFeed((current) => current ? { ...current, next_cursor: null } : current);
    setFilters((current) => ({ ...current, [name]: value }));
    setFeedback("");
    logPersonalizedEvent("jobs_filter_changed", { route: "/jobs", filterName: name, dataMode: personalizedDataMode });
  }

  function clearFilters() {
    filtersTouchedRef.current = true;
    loadMoreAbortRef.current?.abort();
    setFeed((current) => current ? { ...current, next_cursor: null } : current);
    setFilters(INITIAL_PERSONALIZED_JOB_FILTERS);
    setFeedback("Filters cleared.");
  }

  function setRawUserState(id, state) {
    const matches = (job) => String(job.canonical_job_id || job.posting_id) === String(id);
    setFeed((current) => current ? { ...current, jobs: (current.jobs || []).map((job) => matches(job) ? { ...job, user_state: state } : job) } : current);
    setDetailJob((current) => current && matches(current) ? { ...current, user_state: state } : current);
  }

  async function saveJob(job) {
    const nextState = job.userState === "saved" ? "none" : "saved";
    setBusyAction("save");
    try {
      await request(`/personalized-jobs/${encodeURIComponent(job.id)}/save`, { method: nextState === "none" ? "DELETE" : "POST", body: {} });
      setRawUserState(job.id, nextState);
      setFeedback(nextState === "saved" ? `${job.title} saved.` : `${job.title} removed from saved jobs.`);
      logPersonalizedEvent(nextState === "saved" ? "job_saved" : "job_unsaved", { route: "/jobs", jobId: job.id, dataMode: job.dataMode || personalizedDataMode });
    } catch (error) {
      setFeedback(error?.message || "Unable to update this saved job.");
    } finally {
      setBusyAction("");
    }
  }

  async function toggleHide() {
    if (!selectedJob) return;
    const hiding = selectedJob.userState !== "hidden";
    setBusyAction("hide");
    try {
      await request(`/personalized-jobs/${encodeURIComponent(selectedJob.id)}/${hiding ? "hide" : "restore"}`, { method: "POST", body: {} });
      setRawUserState(selectedJob.id, hiding ? "hidden" : "none");
      setFeedback(hiding ? "This job is hidden. You can restore it from Hidden jobs." : "This job is back in your shortlist.");
    } catch (error) {
      setFeedback(error?.message || "Unable to update this job.");
    } finally {
      setBusyAction("");
    }
  }

  async function markApplied() {
    if (!selectedJob) return false;
    if (selectedJob.userState === "applied") return true;
    setBusyAction("applied");
    try {
      await request(`/personalized-jobs/${encodeURIComponent(selectedJob.id)}/applied`, { method: "POST", body: {} });
      setRawUserState(selectedJob.id, "applied");
      setFeedback("Marked as applied.");
      logPersonalizedEvent("application_marked_applied", { route: "/jobs", jobId: selectedJob.id, dataMode: personalizedDataMode });
      setConfirmApply(false);
      return true;
    } catch (error) {
      setFeedback(error?.message || "Unable to mark this job as applied.");
      return false;
    } finally {
      setBusyAction("");
    }
  }

  async function reportJob(reason) {
    if (!selectedJob) return;
    setReportOpen(false);
    try {
      await request(`/personalized-jobs/${encodeURIComponent(selectedJob.id)}/report`, { method: "POST", body: { reason_code: reason } });
      setFeedback("Thanks. Your report was recorded for this job.");
      logPersonalizedEvent("job_relevance_feedback", {
        route: "/jobs",
        jobId: selectedJob.id,
        feedbackReasonCode: reason,
        dataMode: personalizedDataMode,
      });
    } catch (error) {
      setFeedback(error?.message || "Unable to send this report.");
    }
  }

  async function saveSearch(name, filterSetId, criteria = filters) {
    setFilterSetsBusy(true);
    setFilterSetsError("");
    try {
      const saved = await request("/personalized-jobs/filter-sets", { method: "POST", body: { name, filter_set_id: filterSetId, filters: toPersonalizedJobsFilterPayload(criteria) } });
      setSavedFilterSets((current) => [saved, ...current.filter((item) => item.filter_set_id !== saved.filter_set_id)]);
      setActiveFilterSetId(saved.filter_set_id);
      setFeedback(`Saved ${name}.`);
      return true;
    } catch (error) {
      setFilterSetsError(error?.message || "Unable to save this search.");
      return false;
    } finally {
      setFilterSetsBusy(false);
    }
  }

  async function activateFilterSet(item) {
    setFilterSetsBusy(true);
    setFilterSetsError("");
    try {
      const saved = await request(`/personalized-jobs/filter-sets/${encodeURIComponent(item.filter_set_id)}/activate`, { method: "POST", body: {} });
      filtersTouchedRef.current = true;
      setFilters(filtersFromSavedSearch(saved));
      setActiveFilterSetId(item.filter_set_id);
    } catch (error) {
      setFilterSetsError(error?.message || "Unable to activate this filter.");
    } finally {
      setFilterSetsBusy(false);
    }
  }

  async function deleteFilterSet(filterSetId) {
    setFilterSetsBusy(true);
    setFilterSetsError("");
    try {
      await request(`/personalized-jobs/filter-sets/${encodeURIComponent(filterSetId)}`, { method: "DELETE" });
      setSavedFilterSets((current) => current.filter((item) => item.filter_set_id !== filterSetId));
      if (activeFilterSetId === filterSetId) setActiveFilterSetId("");
      return true;
    } catch (error) {
      setFilterSetsError(error?.message || "Unable to delete this filter.");
      return false;
    } finally {
      setFilterSetsBusy(false);
    }
  }

  async function openImproveResume() {
    if (!selectedJob) return;
    setImproveOpen(true);
    setImproveResult(null);
    try {
      const result = await request(`/personalized-jobs/${encodeURIComponent(selectedJob.id)}/improve-resume`, { method: "POST", body: { mode: "review" } });
      setImproveResult(result);
    } catch (error) {
      setFeedback(error?.message || "Evidence review is unavailable.");
    }
  }

  async function loadMore() {
    if (!canSearch || !feed?.next_cursor || loading || loadingMoreRef.current) return;
    loadingMoreRef.current = true;
    const controller = new AbortController();
    loadMoreAbortRef.current = controller;
    setLoadingMore(true);
    try {
      const cursor = feed.next_cursor;
      const query = buildPersonalizedJobsQuery(filters, { cursor, limit: 25, view: "cards" });
      const payload = await request(external ? `/personalized-jobs/external?cursor=${encodeURIComponent(cursor)}` : `/personalized-jobs?${query}`, { signal: controller.signal, timeoutMs: JOBS_FEED_TIMEOUT_MS });
      setFeed((current) => current?.next_cursor === cursor
        ? { ...payload, total: payload?.total ?? current.total, jobs: [...(current.jobs || []), ...(payload?.jobs || [])] } : current);
    } catch (error) {
      if (!controller.signal.aborted) setFeedback(error?.message || "Unable to load more jobs.");
    } finally {
      if (loadMoreAbortRef.current === controller) loadMoreAbortRef.current = null;
      loadingMoreRef.current = false;
      setLoadingMore(false);
    }
  }

  useEffect(() => {
    const root = listBodyRef.current;
    const sentinel = loadMoreSentinelRef.current;
    if (!root || !sentinel || !feed?.next_cursor || typeof IntersectionObserver === "undefined") return undefined;
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) void loadMore();
    }, { root, rootMargin: "0px 0px 150px 0px" });
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, [feed?.next_cursor, loadingMore, jobs.length, showMobileList, routeJobId]);

  function selectJob(job) {
    setSelectedJobId(job.id);
    setDetailJob(null);
    navigate(`${jobsPath}/${encodeURIComponent(job.id)}${location.state?.preparationTask ? `?prepare=1&task=${encodeURIComponent(location.state.preparationTask)}` : ""}`, { state: { jobFilters: filters } });
  }

  function applyToJob() {
    if (!selectedJob?.applicationEntryUrl) {
      setFeedback("No application or original job link is available for this job.");
      return;
    }
    logPersonalizedEvent(selectedJob.applicationEntryKind === "direct_apply" ? "apply_link_opened" : "job_posting_opened_for_apply", { route: "/jobs", jobId: selectedJob.id, dataMode: personalizedDataMode });
    if(selectedJob.userState !== 'applied') setConfirmApply(true);
  }

  function openNetwork() {
    setFeedback("Network connections are not available in this Jobs API response yet.");
  }

  const detailContent = selectedJob ? <>
    <div className="jobs-detail-toolbar"><div className="job-detail-back"><button className="job-detail-close" aria-label="Back to jobs" onClick={() => navigate(jobsPath, { state: { jobFilters: filters } })} type="button"><Icon>close</Icon></button>{selectedJob.applicantLabel && selectedJob.applicantLabel !== "Unknown" ? <span className="job-detail-applicants">{selectedJob.applicantLabel}</span> : null}</div><div className="jobs-detail-toolbar__actions"><button className="job-detail-round" aria-label={selectedJob.userState === 'hidden' ? 'Restore job' : 'Hide job'} onClick={toggleHide} type="button"><Icon>block</Icon></button><button className="job-detail-round" aria-label={selectedJob.userState === 'saved' ? 'Saved' : 'Save'} aria-pressed={selectedJob.userState === 'saved'} disabled={busyAction === 'save'} onClick={() => saveJob(selectedJob)} type="button"><Icon>{selectedJob.userState === 'saved' ? 'favorite' : 'favorite_border'}</Icon></button>{selectedJob.applicationEntryUrl ? <a className="jobs-primary-button" href={selectedJob.applicationEntryUrl} onClick={applyToJob} rel="noopener noreferrer" target="_blank">APPLY NOW <Icon>north_east</Icon></a> : <button className="jobs-primary-button" disabled type="button">APPLY NOW <Icon>north_east</Icon></button>}</div></div>
    <div className="jobs-detail-scroll">
      {detailJob?.external_job && detailJob.enrichment_state === "unavailable" ? <div className="jobs-feedback" role="status">Some job details could not be generated. The employer text is available.<button className="jobs-outline-button" disabled={busyAction === "enrich"} onClick={async () => { setBusyAction("enrich"); try { const result = await request("/personalized-jobs/import", { method: "POST", body: { url: detailJob.canonical_url, retry_enrichment: true }, timeoutMs: 120000 }); if (result.job) setDetailJob(result.job); } catch (error) { setFeedback(error?.message || "Unable to generate job details. Try again."); } finally { setBusyAction(""); } }} type="button">{busyAction === "enrich" ? "Loading?" : "Retry"}</button></div> : null}
      <div className="jobs-cv-layout"><div className="jobs-cv-main"><ReadableJob key={selectedJob.id} connections={detailsLoaded ? <JobConnections reference job={selectedJob} request={request} /> : null} confirmations={cvConfirmations[cvOwnerKey] || {}} onConfirmations={value => setCvConfirmations(current => ({ ...current, [cvOwnerKey]: value }))} company={{ name: selectedJob.company, profile: selectedJob.companyProfile }} detailsLoaded={detailsLoaded} detailError={detailError} job={selectedJob} onHide={toggleHide} onImprove={openImproveResume} onPrepare={() => {setPreparing(false);setCvOpen(true);}} onReport={() => setReportOpen(true)} />
</div></div>
      {cvOpen ? <CvCustomization key={cvOwnerKey} job={selectedJob} userId={user?.user_id} request={request} initialConfirmations={cvConfirmations[cvOwnerKey] || {}} initialAssetId={cvAssetId} onClose={() => setCvOpen(false)} /> : null}
      {preparing ? <ApplicationPreparation key={cvOwnerKey} job={selectedJob} userId={user?.user_id} request={request} initialTask={preparationTask} onApply={applyToJob} onClose={() => setPreparing(false)} onCustomize={id => {setCvAssetId(id || ""); setPreparing(false); setCvOpen(true);}} /> : null}
      {confirmApply ? <ApplyConfirmation busy={busyAction === 'applied'} onClose={() => setConfirmApply(false)} onConfirm={markApplied}/> : null}
      {improveOpen ? <ImproveResumeReview job={selectedJob} onClose={() => setImproveOpen(false)} onCustomize={() => { setImproveOpen(false); setCvOpen(true); }} result={improveResult} /> : null}
    </div>
  </> : <div className="jobs-empty jobs-empty--detail"><Icon>work_off</Icon><strong>{detailError || (routeJobId ? "Loading job details" : "Select a job")}</strong><span>{detailError ? "Return to the job list and try again." : routeJobId ? "Runr is loading this job." : "Choose a role from the shortlist to see details."}</span></div>;

  return <div className={external ? `jobs-experience jobs-experience--external ${routeJobId ? "jobs-experience--reference-detail" : ""}` : `jobs-experience ${!routeJobId ? "jobs-experience--recommendations" : "jobs-experience--reference-detail"}`}>
    {external ? <><section className="jobs-search-heading"><div><h1>External jobs</h1><p>Add a job posting link to view and prepare it with Runr.</p></div><Link className="jobs-text-link" to="/jobs">Recommended jobs</Link></section>{!routeJobId ? <ExternalJobImport connected={isConnected} request={request} onImported={job => { setFeedAttempt(value => value + 1); selectJob(toPersonalizedJobView(job)); }} /> : null}</> : <>
    {headerSearchTarget ? createPortal(<CompanySearch connected={isConnected} onClear={() => {
      filtersTouchedRef.current = true;
      setFilters((current) => ({ ...current, query: "", companyId: "", companyLabel: "" }));
    }} onQuery={(value) => {
      filtersTouchedRef.current = true;
      setFilters((current) => ({ ...current, query: value, companyId: "", companyLabel: "" }));
    }} onSelect={(company) => {
      filtersTouchedRef.current = true;
      setFilters({ ...INITIAL_PERSONALIZED_JOB_FILTERS, companyId: company.company_id, companyLabel: company.name });
    }} request={request} selected={Boolean(filters.companyId)} value={filters.companyLabel || filters.query} />, headerSearchTarget) : null}
    {!routeJobId ? <section className="jobs-search-bar" aria-label="Job search filters">
    <div className="jobs-search-bar__filters">
      <QuickJobFilter filters={filters} icon="location_on" label="Location" name="location" onApply={(next) => { filtersTouchedRef.current = true; setFilters(next); }} />
      <QuickJobFilter filters={filters} icon="badge" label="Job Function" name="role" onApply={(next) => { filtersTouchedRef.current = true; setFilters(next); }} />
      {[["experienceLevel", "Experience Level", "stairs"], ["employmentType", "Job Type", "work_outline"], ["workArrangement", "Work Model", "home_work"], ["datePosted", "Date Posted", "schedule"], ["industry", "Industry", "apartment"], ["requiredExperience", "Years of Experience", "timeline"]].map(([name, label, icon]) => <QuickJobFilter filters={filters} icon={icon} key={name} label={label} name={name} onApply={(next) => { filtersTouchedRef.current = true; setFilters(next); }} />)}
    </div><div className="jobs-search-bar__actions">
      <button aria-pressed={Boolean(filters.employerSiteOnly)} className={["jobs-filter-pill", filters.employerSiteOnly ? "is-active" : ""].join(" ")} title="Only jobs sourced directly from employer career websites and hiring platforms" onClick={() => { const toggle = () => { filtersTouchedRef.current = true; setFilters((current) => ({ ...current, employerSiteOnly: !current.employerSiteOnly })); }; if (!filters.employerSiteOnly && !hasSeen('hidden')) openGuidance('hidden', {onContinue:toggle}); else toggle(); }} type="button"><Icon>travel_explore</Icon><span>Hidden Jobs</span></button>
      <button className={["jobs-filter-pill", activeFilterCount ? "is-active" : ""].join(" ")} onClick={() => { setFilterSection("Basic Job Criteria"); setFiltersOpen(true); }} type="button"><Icon>tune</Icon><span>All Filters</span><Icon className="jobs-filter-pill__chevron">expand_more</Icon></button>
      <button aria-expanded={showFilterSets} aria-label="Saved filters" className="jobs-search-link" onClick={() => setShowFilterSets((value) => !value)} type="button"><Icon>bookmark</Icon>Saved filters</button>
      {activeFilterCount ? <button className="jobs-search-link jobs-search-link--muted" onClick={clearFilters} type="button">Clear all filters</button> : null}
      <label className="jobs-sort-select"><span>Sort by</span><select aria-label="Sort jobs" onChange={(event) => updateFilter("sort", event.target.value)} value={filters.sort}>{JOB_SORT_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
    </div>
    </section> : null}
    </>}
    {canSearch && feedError && !feed ? <div className="jobs-feedback" role="alert"><Icon>cloud_off</Icon><span>Jobs are temporarily unavailable. Runr could not read the published catalog.</span><button className="jobs-outline-button" onClick={retryFeed} type="button">Retry</button></div> : null}
    {feedback ? <div className="jobs-feedback" role="status"><Icon>check_circle</Icon>{feedback}<button aria-label="Dismiss" onClick={() => setFeedback("")} type="button"><Icon>close</Icon></button></div> : null}
    <div className={`jobs-content-layout ${routeJobId ? "jobs-content-layout--detail" : ""}`}>
    {!routeJobId && !external ? <AccountSetupPanel>
      {!external && !routeJobId && showFilterSets ? <SavedFiltersPanel onAdd={() => { setEditingFilterSet(null); setSaveFilterOnOpen(true); setFilterSection("Basic Job Criteria"); setFiltersOpen(true); }} activeId={activeFilterSetId} busy={filterSetsBusy || !filtersReady} error={filterSetsError} items={savedFilterSets} modified={Boolean(activeFilterSetId && JSON.stringify(toPersonalizedJobsFilterPayload(filters)) !== JSON.stringify(toPersonalizedJobsFilterPayload(filtersFromSavedSearch(savedFilterSets.find((item) => item.filter_set_id === activeFilterSetId)))))} onActivate={activateFilterSet} onEdit={item => { setEditingFilterSet(item); setSaveFilterOnOpen(true); setFilterSection("Basic Job Criteria"); setFiltersOpen(true); }} /> : null}
    </AccountSetupPanel> : null}
    {routeJobId && selectedJob ? <CvTools key={selectedJob.id} hasLetter={Boolean(readLetter(user?.user_id,selectedJob.id)?.text)} onCustomize={() => setCvOpen(true)} onAnalyze={openImproveResume} onLetter={() => {setPreparationTask("letter"); setPreparing(true);}} /> : null}
    <div className={["jobs-workspace", routeJobId ? "jobs-workspace--detail-only" : "jobs-workspace--cards-only", showMobileList ? "jobs-workspace--mobile-list" : "", isMobile && routeJobId ? "jobs-workspace--mobile-detail" : ""].join(" ")}>
      {!routeJobId ? <aside className="jobs-list-panel"><div className="jobs-list-panel__body" ref={listBodyRef}>{!canSearch ? <div className="jobs-empty"><Icon>work</Icon><strong>Choose a Job Function</strong><span>Select at least one Job Function to find relevant jobs.</span><button className="jobs-primary-button" onClick={() => { setFilterSection("Basic Job Criteria"); setFiltersOpen(true); }} type="button">Choose Job Function</button></div> : loading && !feed ? <div className="jobs-empty"><Icon>progress_activity</Icon><strong>Loading jobs</strong></div> : jobs.length ? <>{jobs.map((job) => <JobListCard isSaved={job.userState === "saved"} job={job} key={job.id} onSave={saveJob} onSelect={() => selectJob(job)} onPrepare={() => navigate(`${jobsPath}/${encodeURIComponent(job.id)}?prepare=1`, {state:{jobFilters:filters}})} selected={selectedJob?.id === job.id} />)}{feed?.next_cursor ? <><div aria-label="More jobs available" className="jobs-load-more-sentinel" ref={loadMoreSentinelRef} role="status">{loadingMore ? <><Icon>progress_activity</Icon>Loading more jobs...</> : null}</div><button className="jobs-load-more jobs-load-more--fallback" disabled={loadingMore} onClick={loadMore} type="button">{loadingMore ? "Loading..." : "Load more jobs"}</button></> : null}</> : <div className="jobs-empty"><Icon>search_off</Icon><strong>{external ? "Add your first job" : "No jobs match"}</strong><span>{external ? "Paste a job posting URL above." : "Clear a filter to see more roles."}</span>{!external ? <button className="jobs-outline-button" onClick={clearFilters} type="button">Clear filters</button> : null}</div>}</div></aside> : null}
      {routeJobId ? <section className="jobs-detail-panel">{detailContent}</section> : null}

    </div>
    </div>
    {filtersOpen ? <AllJobFilters request={request} filters={editingFilterSet ? filtersFromSavedSearch(editingFilterSet) : filters} initialName={editingFilterSet?.name || ''} onDelete={editingFilterSet ? () => deleteFilterSet(editingFilterSet.filter_set_id) : undefined} initialSection={filterSection} initialSave={saveFilterOnOpen} onApply={async (next, name) => { if (name && !await saveSearch(name, editingFilterSet?.filter_set_id, next)) return false; filtersTouchedRef.current = true; setFilters(next); setFiltersOpen(false); setSaveFilterOnOpen(false); setEditingFilterSet(null); return true; }} onClose={() => { setFiltersOpen(false); setSaveFilterOnOpen(false); setEditingFilterSet(null); }} /> : null}
    {reportOpen ? <ReportDialog onClose={() => setReportOpen(false)} onSubmit={reportJob} /> : null}
  </div>;
}
