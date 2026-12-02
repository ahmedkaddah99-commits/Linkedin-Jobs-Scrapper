import {cleanJobTitle} from './jobCardPresentation.js';
export const INITIAL_PERSONALIZED_JOB_FILTERS = {
  query: "",
  location: "",
  workArrangement: "all",
  employmentType: "all",
  experienceLevel: "all",
  availability: "",
  category: "",
  datePosted: "all",
  employerSiteOnly: false,
  salaryMin: "",
  salaryMax: "",
  salaryCurrency: "",
  language: "",
  workAuthorization: "",
  sponsorship: "",
  company: "",
  companyId: "",
  companyLabel: "",
  industry: [],
  companySize: "",
  companyStage: "",
  fundingStage: "",
  fundingMin: "",
  fundingMax: "",
  foundedYearMin: "",
  foundedYearMax: "",
  fundingYearMin: "",
  fundingYearMax: "",
  hiddenCompanies: "",
  education: "",
  preferredMajor: "",
  securityClearance: "",
  liftingRequirement: "",
  sort: "newest",
  role: [], excludedTitle: [], country: "", excludedIndustry: [], skillsInclude: [], skillsExclude: [], roleType: "",
  requiredExperienceMin: "", requiredExperienceMax: "", h1bSponsorship: false,
  excludeSecurityClearance: false, excludeCitizenshipRequired: false, excludeStaffingAgency: false,
};

const DATE_POSTED_DAYS = { "24h": "1", "3d": "3", "7d": "7", "30d": "30" };
const MORE_DATE_POSTED_DAYS = { past_24_hours: "1", past_7_days: "7", past_30_days: "30" };
const MORE_SORT_MODES = { most_recent: "newest", most_suitable: "priority", least_competitive: "least_competitive", salary_high_to_low: "newest", salary_low_to_high: "newest", company_name: "newest" };

function text(value) {
  return String(value ?? "").trim();
}

const INTERNAL_JOB_KEYS = new Set([
  "source_ats",
  "source_observation_id",
  "observation_url",
  "original_url",
  "provenance_url",
  "provenance",
  "internal_provenance",
  "source_identifier",
  "canonical_url",
  "description_version",
  "version_id",
  "content_hash",
  "observed_at",
]);

function stripInternalJobFields(value) {
  if (Array.isArray(value)) return value.map(stripInternalJobFields);
  if (!value || typeof value !== "object") return value;
  return Object.fromEntries(
    Object.entries(value)
      .filter(([key]) => !INTERNAL_JOB_KEYS.has(String(key).toLowerCase()))
      .map(([key, item]) => [key, stripInternalJobFields(item)]),
  );
}

function firstValue(value) {
  if (Array.isArray(value)) return text(value[0]);
  return text(value);
}

function unknown(value, fallback = "Unknown") {
  return text(value) || fallback;
}

function normalizeArrangement(value) {
  const normalized = text(value).toLowerCase().replace(/[\s-]+/g, "_");
  if (["remote", "hybrid", "onsite", "on_site", "in_person"].includes(normalized)) {
    return normalized === "on_site" || normalized === "in_person" ? "onsite" : normalized;
  }
  return normalized || "unknown";
}

export function hasSelectedJobFunction(filters = {}) {
  const roles = Array.isArray(filters.role) ? filters.role : [filters.role];
  return roles.some((role) => text(role).length > 0);
}

export function buildPersonalizedJobsQuery(filters = {}, { cursor = "", includeHidden = false, limit = 25, omitSort = false, view = "cards" } = {}) {
  const params = new URLSearchParams();
  const values = {
    q: filters.query,
    location: filters.location,
    work_arrangement: filters.workArrangement !== "all" ? filters.workArrangement : "",
    employment_type: filters.employmentType !== "all" ? filters.employmentType : "",
    experience_level: filters.experienceLevel !== "all" ? filters.experienceLevel : "",
    availability: filters.availability,
    category: filters.category,
    salary_min: filters.salaryMin,
    salary_max: filters.salaryMax,
    language: filters.language,
    work_authorization: filters.workAuthorization,
    sponsorship: filters.sponsorship,
    company: filters.company,
    company_id: filters.companyId,
    industry: filters.industry,
    company_size: filters.companySize,
    company_stage: filters.companyStage,
    funding_stage: filters.fundingStage,
    funding_min: filters.fundingMin,
    funding_max: filters.fundingMax,
    founded_year_min: filters.foundedYearMin,
    founded_year_max: filters.foundedYearMax,
    funding_year_min: filters.fundingYearMin,
    funding_year_max: filters.fundingYearMax,
    hidden_companies: filters.hiddenCompanies,
    education: filters.education,
    preferred_major: filters.preferredMajor,
    security_clearance: filters.securityClearance,
    lifting_requirement: filters.liftingRequirement,
    sort: filters.sort === "best" ? "priority" : (filters.sort || MORE_SORT_MODES[filters.sort_by] || filters.sort_by),
    posted_within_days: DATE_POSTED_DAYS[Array.isArray(filters.datePosted) ? filters.datePosted[0] : filters.datePosted] || MORE_DATE_POSTED_DAYS[filters.posting_age] || "",
    role: filters.role, excluded_title: filters.excludedTitle, country: filters.country,
    excluded_industry: filters.excludedIndustry, skills_include: filters.skillsInclude, skills_exclude: filters.skillsExclude,
    role_type: filters.roleType, required_experience_min: filters.requiredExperienceMin, required_experience_max: filters.requiredExperienceMax,
    h1b_sponsorship: filters.h1bSponsorship || "", exclude_security_clearance: filters.excludeSecurityClearance || "",
    employer_site_only: filters.employerSiteOnly || "",
    exclude_citizenship_required: filters.excludeCitizenshipRequired || "", exclude_staffing_agency: filters.excludeStaffingAgency || "",
    simple_application: filters.simple_application,
    exclude_applied: filters.exclude_applied,
    exclude_saved: filters.exclude_saved,
    cover_letter_required: filters.cover_letter_required,
    referral_available: filters.referral_available,
    recruiter_contact_available: filters.recruiter_contact_available,
    applicant_count_max: filters.applicant_count_max,
    apply_method: filters.apply_method,
    salary_currency: filters.salaryCurrency || filters.salary_currency,
    salary_period: filters.salary_period,
    salary_disclosed: filters.salary_disclosed,
    compensation_types: filters.compensation_types,
    workplace_type: filters.workplace_type,
    remote_scope: filters.remote_scope,
    travel_percent_max: filters.travel_percent_max,
    relocation_assistance: filters.relocation_assistance,
    degree_requirement: filters.degree_requirement,
    fields_of_study: filters.fields_of_study,
    certifications: filters.certifications,
    professional_license: filters.professional_license,
    visa_sponsorship: filters.visa_sponsorship,
    work_authorization_required: filters.work_authorization_required,
    citizenship_required: filters.citizenship_required,
    security_clearance_detail: filters.security_clearance,
    company_include: filters.company_include,
    company_exclude: filters.company_exclude,
    company_type: filters.company_type,
    headquarters_location: filters.headquarters_location,
    keywords_include: filters.keywords_include,
    keywords_exclude: filters.keywords_exclude,
    years_experience_min: filters.years_experience_min,
    years_experience_max: filters.years_experience_max,
    management_role: filters.management_role,
    languages: filters.languages,
    benefits: filters.benefits,
    verified_posting: filters.verified_posting,
    has_company_profile: filters.has_company_profile,
    has_closing_date: filters.has_closing_date,
    source_type: filters.source_type,
  };
  Object.entries(values).forEach(([key, value]) => {
    if (key === "sort" && omitSort) return;
    if (Array.isArray(value)) value.forEach((item) => { if (text(item)) params.append(key, text(item)); });
    else if (text(value)) params.set(key, text(value));
  });
  if (cursor) params.set("cursor", cursor);
  params.set("limit", String(Math.max(1, Math.min(100, Number(limit) || 25))));
  if (view) params.set("view", text(view));
  if (includeHidden) params.set("include_hidden", "true");
  return params.toString();
}

export function countPersonalizedJobFilters(filters = {}) {
  const known = [
    ["location", filters.location],
    ["workArrangement", filters.workArrangement !== "all" ? filters.workArrangement : ""],
    ["employmentType", filters.employmentType !== "all" ? filters.employmentType : ""],
    ["experienceLevel", filters.experienceLevel !== "all" ? filters.experienceLevel : ""],
    ["category", filters.category],
    ["datePosted", filters.datePosted !== "all" ? filters.datePosted : ""],
    ["salaryMin", filters.salaryMin],
    ["salaryMax", filters.salaryMax],
    ["language", filters.language],
    ["workAuthorization", filters.workAuthorization],
    ["sponsorship", filters.sponsorship],
    ["company", filters.company],
    ["industry", filters.industry],
    ["companySize", filters.companySize],
    ["companyStage", filters.companyStage],
    ["fundingStage", filters.fundingStage],
    ["fundingMin", filters.fundingMin],
    ["fundingMax", filters.fundingMax],
    ["foundedYearMin", filters.foundedYearMin],
    ["foundedYearMax", filters.foundedYearMax],
    ["fundingYearMin", filters.fundingYearMin],
    ["fundingYearMax", filters.fundingYearMax],
    ["hiddenCompanies", filters.hiddenCompanies],
    ["education", filters.education],
    ["preferredMajor", filters.preferredMajor],
    ["securityClearance", filters.securityClearance],
    ["liftingRequirement", filters.liftingRequirement],
  ];
  const knownKeys = new Set(known.map(([key]) => key));
  const extra = Object.entries(filters).filter(([key, value]) => !knownKeys.has(key) && !["query", "sort", "companyLabel"].includes(key) && (Array.isArray(value) ? value.length : value === true || (value !== false && text(value))));
  return [...known.filter(([, value]) => text(value)), ...extra].length;
}

export function toPersonalizedJobsFilterPayload(filters = {}) {
  // Availability is a catalog filter and must survive named-filter persistence.
  const query = {};
  const values = {
    availability: filters.availability,
    q: filters.query,
    location: filters.location,
    work_arrangement: filters.workArrangement !== "all" ? filters.workArrangement : "",
    employment_type: filters.employmentType !== "all" ? filters.employmentType : "",
    experience_level: filters.experienceLevel !== "all" ? filters.experienceLevel : "",
    category: filters.category,
    salary_min: filters.salaryMin,
    salary_max: filters.salaryMax,
    salary_currency: filters.salaryCurrency,
    language: filters.language,
    work_authorization: filters.workAuthorization,
    sponsorship: filters.sponsorship,
    posted_within_days: DATE_POSTED_DAYS[Array.isArray(filters.datePosted) ? filters.datePosted[0] : filters.datePosted] || "",
    company: filters.company,
    company_id: filters.companyId,
    company_label: filters.companyLabel,
    sort: filters.sort,
    industry: filters.industry,
    company_size: filters.companySize,
    company_stage: filters.companyStage,
    funding_stage: filters.fundingStage,
    funding_min: filters.fundingMin,
    funding_max: filters.fundingMax,
    founded_year_min: filters.foundedYearMin,
    founded_year_max: filters.foundedYearMax,
    funding_year_min: filters.fundingYearMin,
    funding_year_max: filters.fundingYearMax,
    hidden_companies: filters.hiddenCompanies,
    education: filters.education,
    preferred_major: filters.preferredMajor,
    security_clearance: filters.securityClearance,
    lifting_requirement: filters.liftingRequirement,
    role: filters.role, excluded_title: filters.excludedTitle, country: filters.country,
    excluded_industry: filters.excludedIndustry, skills_include: filters.skillsInclude, skills_exclude: filters.skillsExclude,
    role_type: filters.roleType, required_experience_min: filters.requiredExperienceMin, required_experience_max: filters.requiredExperienceMax,
    h1b_sponsorship: filters.h1bSponsorship, exclude_security_clearance: filters.excludeSecurityClearance,
    employer_site_only: filters.employerSiteOnly || "",
    exclude_citizenship_required: filters.excludeCitizenshipRequired, exclude_staffing_agency: filters.excludeStaffingAgency,
  };
  Object.entries(values).forEach(([key, value]) => {
    if (Array.isArray(value) ? value.length : value === true || (value !== false && text(value))) query[key] = value;
  });
  return query;
}

export function formatJobDate(value, now = Date.now()) {
  const raw = text(value);
  if (!raw) return "Unknown date";
  const timestamp = Date.parse(raw);
  if (!Number.isFinite(timestamp)) return raw;
  const age = Math.max(0, now - timestamp);
  const minutes = Math.floor(age / 60000);
  if (minutes < 60) return `${Math.max(1, minutes)}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 7) return `${days}d ago`;
  return new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short", year: "numeric" }).format(timestamp);
}

function currencySymbol(currency) {
  const normalized = text(currency).toUpperCase();
  return { EUR: "€", USD: "$", GBP: "£", CHF: "CHF " }[normalized] || (normalized ? `${normalized} ` : "");
}

export function formatSalary(value) {
  if (!value) return "Unknown";
  if (typeof value === "string") return text(value) || "Unknown";
  if (typeof value !== "object") return "Unknown";
  const minimum = Number(value.min ?? value.minimum ?? value.lower);
  const maximum = Number(value.max ?? value.maximum ?? value.upper);
  const currency = currencySymbol(value.currency || value.currency_code);
  const formatAmount = (amount) => Number.isFinite(amount) ? `${currency}${Math.round(amount).toLocaleString()}` : "";
  if (Number.isFinite(minimum) && Number.isFinite(maximum)) return `${formatAmount(minimum)}–${formatAmount(maximum)}`;
  if (Number.isFinite(minimum)) return `${formatAmount(minimum)}+`;
  if (Number.isFinite(maximum)) return `Up to ${formatAmount(maximum)}`;
  return "Unknown";
}

function descriptionSummary(description) {
  const normalized = text(description).replace(/\s+/g, " ");
  if (!normalized) return "No verified description is available for this job.";
  return normalized.length > 190 ? `${normalized.slice(0, 187)}…` : normalized;
}

function isLinkedInJobDetailUrl(value) {
  try {
    const parsed = new URL(text(value));
    const host = text(parsed.hostname).toLowerCase().replace(/^www\./, "");
    return (host === "linkedin.com" || host.endsWith(".linkedin.com"))
      && parsed.pathname.toLowerCase().startsWith("/jobs/view/");
  } catch {
    return false;
  }
}

function approvedApplyUrl(job) {
  const value = text(job.apply_url || job.direct_apply_url);
  if (!value || isLinkedInJobDetailUrl(value)) return "";
  return value;
}

function approvedViewJobUrl(job) {
  for (const value of [job.job_detail_url, job.user_facing_url]) {
    try {
      const parsed = new URL(text(value));
      if (parsed.protocol === "https:" || parsed.protocol === "http:") return text(value);
    } catch {
      // Try the next source-backed job URL.
    }
  }
  return "";
}

export function evaluationLabel(evaluation = {}) {
  const status = text(evaluation.status).toLowerCase();
  if (status === "eligible") return "Eligible match";
  if (status === "uncertain") return "Needs review";
  if (status === "not_evaluated") return "Not evaluated";
  const state = text(evaluation.state).toLowerCase();
  if (state === "loading") return "Evaluation loading";
  if (state === "stale") return "Evaluation stale";
  if (state === "partial") return "Partial evaluation";
  if (state === "unavailable") return "Evaluation unavailable";
  return "Evaluation unknown";
}

export function toPersonalizedJobView(job = {}) {
  const safeJob = stripInternalJobFields({
    ...job,
    source: job.source || job.source_ats || "",
  });
  const id = text(safeJob.canonical_job_id || safeJob.posting_id);
  const company = unknown(safeJob.company, "Unknown company");
  const experienceLevel = unknown(safeJob.experience_level);
  const workArrangement = normalizeArrangement(safeJob.work_arrangement);
  const description = text(safeJob.description);
  const evaluation = safeJob.evaluation && typeof safeJob.evaluation === "object" ? safeJob.evaluation : {};
  const runrSummary = safeJob.runr_summary && typeof safeJob.runr_summary === "object" ? safeJob.runr_summary : {};
  const structuredDescription = safeJob.structured_description && typeof safeJob.structured_description === "object" ? safeJob.structured_description : {};
  const originalPosting = safeJob.original_posting && typeof safeJob.original_posting === "object" ? safeJob.original_posting : {};
  const matchIntelligence = safeJob.match_intelligence && typeof safeJob.match_intelligence === "object"
    ? safeJob.match_intelligence
    : (evaluation.match_intelligence && typeof evaluation.match_intelligence === "object" ? evaluation.match_intelligence : {});
  const companyDetail = safeJob.company_detail && typeof safeJob.company_detail === "object" ? safeJob.company_detail : {};
  const companyProfile = companyDetail.profile && typeof companyDetail.profile === "object"
    ? companyDetail.profile
    : (safeJob.company_profile && typeof safeJob.company_profile === "object" ? safeJob.company_profile : {});
  const languages = Array.isArray(safeJob.languages) ? safeJob.languages.map(text).filter(Boolean) : [];
  const unknownFields = Array.isArray(evaluation.unknown_fields) ? evaluation.unknown_fields.map(text).filter(Boolean) : [];
  const applicantIntelligence = safeJob.applicant_intelligence && typeof safeJob.applicant_intelligence === "object" ? safeJob.applicant_intelligence : {};
  const latestApplicants = applicantIntelligence.latest && typeof applicantIntelligence.latest === "object" ? applicantIntelligence.latest : {};
  const proApplicants = applicantIntelligence.pro && typeof applicantIntelligence.pro === "object" ? applicantIntelligence.pro : null;
  const exactApplicantCount = proApplicants?.latest_count;
  const applicantLabel = Number.isFinite(Number(exactApplicantCount))
    ? `${Number(exactApplicantCount).toLocaleString()} applicants`
    : text(latestApplicants.label) || (applicantIntelligence.state === "available" ? "Applicant data available in Runr Sprint" : "Unknown");
  const applyUrl = approvedApplyUrl(safeJob);
  const viewJobUrl = approvedViewJobUrl(safeJob);
  const applicationEntryUrl = applyUrl || viewJobUrl;
  const applicationEntryKind = applyUrl ? "direct_apply" : (viewJobUrl ? "job_detail" : "unavailable");
  const companyLogoUrl = text(companyProfile.logo_url || companyProfile.fields?.logo?.value);
  const companyMonogram = text(companyProfile.monogram);
  return {
    ...safeJob,
    id,
    company,
    companyDetail,
    companyProfile,
    companyLogoUrl,
    companyMonogram,
    source: text(safeJob.source) || null,
    sourceJobId: text(safeJob.source_job_id) || null,
    title: cleanJobTitle(unknown(safeJob.title, "Untitled job"), company),
    sourceTitle: safeJob.title,
    location: unknown(safeJob.location),
    experienceLevel,
    availability: safeJob.availability || { state: "unverified" },
    languageRequirements: Array.isArray(safeJob.language_requirements) ? safeJob.language_requirements : [],
    jobFunctions: Array.isArray(safeJob.job_functions) ? safeJob.job_functions : [],
    jobClassification: safeJob.job_classification || {},
      experienceLevels: Array.isArray(safeJob.experience_levels) ? safeJob.experience_levels : [],
      requiredExperienceYears: typeof safeJob.required_experience_years === "number" ? safeJob.required_experience_years : null,
      experienceYearsVerified: Boolean(safeJob.experience_years_verified),
    workArrangement,
    employmentType: unknown(safeJob.employment_type),
    category: unknown(safeJob.category),
    description,
    descriptionSummary: descriptionSummary(description),
    salaryLabel: formatSalary(safeJob.salary),
    languages,
    postedAt: safeJob.posted_at || safeJob.first_seen_at || safeJob.last_verified_at || "",
    publishedAt: safeJob.posted_at || "",
    lastVerifiedAt: safeJob.last_verified_at || "",
    applyUrl,
    directApplyUrl: applyUrl,
    viewJobUrl,
    applicationEntryUrl,
    applicationEntryKind,
    lifecycleState: unknown(safeJob.lifecycle_state),
    userState: text(safeJob.user_state) || "none",
    evaluation,
    evaluationLabel: evaluationLabel(evaluation),
    evaluationUnknownFields: unknownFields,
    runrSummary,
    structuredDescription,
    originalPosting,
    descriptionIntelligence: safeJob.description_intelligence && typeof safeJob.description_intelligence === "object" ? safeJob.description_intelligence : {},
    matchIntelligence,
    applicantIntelligence,
    applicantLabel,
    applicantFreshness: text(applicantIntelligence.freshness?.state) || "unknown",
    applicantApplyMethod: text(applicantIntelligence.apply_method) || "unknown",
    priority: safeJob.priority && typeof safeJob.priority === "object" ? safeJob.priority : { state: "unknown", score: null },
    improveResume: matchIntelligence.improve_resume && typeof matchIntelligence.improve_resume === "object" ? matchIntelligence.improve_resume : {},
    externalJob: Boolean(job.external_job),
    enrichmentState: job.enrichment_state || "",
    dataMode: "real",
  };
}

export function unknownCompanyCharacteristics(characteristics = {}) {
  return {
    industry: unknown(characteristics.industry),
    size: unknown(characteristics.size),
    stage: unknown(characteristics.stage),
    fundingStage: unknown(characteristics.funding_stage),
    headquarters: unknown(characteristics.headquarters),
    foundedYear: unknown(characteristics.founded_year),
  };
}

export function companyProfileField(profile = {}, name, fallback = "Unknown") {
  const fields = profile?.fields && typeof profile.fields === "object" ? profile.fields : profile;
  const record = fields?.[name];
  if (!record || typeof record !== "object" || text(record.state).toLowerCase() !== "known" || record.value === null || record.value === undefined || record.value === "") {
    return { value: fallback, state: "unknown", provenance: record?.provenance || {}, verifiedAt: text(record?.verified_at) };
  }
  const value = Array.isArray(record.value) ? record.value.join(", ") : text(record.value);
  return { value: value || fallback, state: value ? "known" : "unknown", provenance: record.provenance || {}, verifiedAt: text(record.verified_at) };
}

export function companyProfileIsUnverified(profile = {}) {
  const fields = profile?.fields && typeof profile.fields === "object" ? profile.fields : profile;
  const names = ["website", "industry", "company_size", "headquarters", "founded_year", "company_stage", "funding_stage", "total_funding", "funding_year", "benefits", "sponsorship", "leadership_type"];
  return names.every((name) => text(fields?.[name]?.state).toLowerCase() !== "known");
}

export function filtersFromSavedSearch(payload = {}) {
  const saved = payload?.filters && typeof payload.filters === "object" ? payload.filters : {};
  return {
    ...INITIAL_PERSONALIZED_JOB_FILTERS,
    query: firstValue(saved.q || saved.search || saved.search_text || saved.query),
    location: saved.location || "",
    workArrangement: saved.work_arrangement || "all",
    employmentType: saved.employment_type || "all",
    experienceLevel: saved.experience_level || saved.experience || "all",
    availability: firstValue(saved.availability),
    category: firstValue(saved.category),
    salaryMin: firstValue(saved.salary_min),
    salaryMax: firstValue(saved.salary_max),
    salaryCurrency: firstValue(saved.salary_currency),
    language: firstValue(saved.language || saved.languages),
    workAuthorization: firstValue(saved.work_authorization),
    sponsorship: firstValue(saved.sponsorship),
    company: saved.company || "",
    companyId: firstValue(saved.company_id),
    companyLabel: firstValue(saved.company_label),
    sort: firstValue(saved.sort) || "newest",
    industry: saved.industry || [],
    companySize: firstValue(saved.company_size),
    companyStage: saved.company_stage || "",
    fundingStage: firstValue(saved.funding_stage),
    fundingMin: firstValue(saved.funding_min),
    fundingMax: firstValue(saved.funding_max),
    foundedYearMin: firstValue(saved.founded_year_min),
    foundedYearMax: firstValue(saved.founded_year_max),
    fundingYearMin: firstValue(saved.funding_year_min),
    fundingYearMax: firstValue(saved.funding_year_max),
    hiddenCompanies: saved.hidden_companies || [],
    education: firstValue(saved.education),
    preferredMajor: firstValue(saved.preferred_major || saved.preferred_majors),
    securityClearance: firstValue(saved.security_clearance),
    liftingRequirement: firstValue(saved.lifting_requirement || saved.physical_requirement),
    datePosted: ({ 1: "24h", 3: "3d", 7: "7d", 30: "30d" })[saved.posted_within_days] || "all",
    role: saved.role || [], excludedTitle: saved.excluded_title || [], country: firstValue(saved.country),
    excludedIndustry: saved.excluded_industry || [], skillsInclude: saved.skills_include || [], skillsExclude: saved.skills_exclude || [],
    roleType: firstValue(saved.role_type), requiredExperienceMin: firstValue(saved.required_experience_min), requiredExperienceMax: firstValue(saved.required_experience_max),
    h1bSponsorship: Boolean(saved.h1b_sponsorship), excludeSecurityClearance: Boolean(saved.exclude_security_clearance),
    employerSiteOnly: saved.employer_site_only === true,
    excludeCitizenshipRequired: Boolean(saved.exclude_citizenship_required), excludeStaffingAgency: Boolean(saved.exclude_staffing_agency),
  };
}
