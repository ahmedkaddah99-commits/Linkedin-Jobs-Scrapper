> Source: deployment/render-turso-r2 | SHA: 58a96674 | Verified: 2026-09-14

# Customer web frontend (WS-8)

## Job detail reference alignment (2026-12-04)

The job reader in JobsWorkspace now follows the authenticated Jobright detail
screen observed through REA on CDP port 9333. Detail routes omit list filters and
use a full-width white reader with a close/applicant/action strip, sticky
Overview/Company section navigation, Share/Report/Original Job Post actions,
compact company/title/facts, and the saved-profile match panel. Company navigation
scrolls within the reader. Share copies the current Runr URL and shows a temporary
confirmation; unavailable clipboard access exposes the URL for manual copying.

The AI Tools rail uses the reference ordering and copy. Its resume card uses the
observed mint/cyan gradient stops, 200% background size, and a two-second linear
horizontal loop; activation clears the highlight for that selected job. Reduced
motion disables the animation. Existing resume customization, letter preparation,
fit analysis, employer application, save and hide APIs remain the action owners.
Report Issue presents the six observed reasons and persists the selected reason
through the existing report endpoint. The dialog supports Escape and focus return.

Connections now sit between the role summary and responsibilities. The three
reference cards use real discovered contacts and confirmed previous-company/school
relations. Company facts and funding use known profile fields; missing company,
contact, applicant and match data are never filled with reference-account values.
The shared reader also applies to external jobs.

Verification: frontend check (unit tests, lint, production build), desktop/mobile
job-detail browser checks, save/back list-cache regression, direct-link feed
isolation, and the existing customize/edit/export/restore journey. Reference
screenshots, stylesheet observations and REA evidence are retained beside the
checkout under runr-jobright-capability-mapping-2026-12-01/job-detail-2026-12-04.
Browser API fixtures establish UI behavior; they do not establish external provider
success or account data equality with Jobright.


## Laptop navigation and filter density (2026-12-03)

The reference sidebar automatically uses a 72px icon rail at desktop widths
below 1600px, or heights at most 760px. An explicit expand/compact control works
until the responsive breakpoint changes. Accessible names and native hover labels
remain available. Mobile retains the full off-canvas drawer. Main content follows
the actual rail width through the sidebar's `data-compact` state.

Jobs sorting now shares the second filter row. The count/sort row above the feed
has been removed, and toolbar vertical padding is reduced. Narrow desktop uses
all eight quick controls on the first row and a 280px account rail. Job totals
appear only while choosing filters: `FilterJobCount` previews the draft through
the existing read-only feed query with `limit=1`. Requests are debounced and
cancelled on changes/unmount; stale responses cannot replace the current count.
Only Confirm applies the draft. Missing roles, invalid ranges, loading and count
failures retain explicit states rather than inventing totals.

## Navigation guidance and upgrade surfaces (2026-12-03)

Owner follow-up: temporary reference artwork is bundled locally under
`frontend/public/images/reference-guidance`, with upstream URLs and SHA-256
hashes in `sources.json`. `GuidanceArtwork` centralizes its use for later Runr
replacement. Autofill and Hidden Jobs use the observed image files, Messages
uses the original empty-state illustration, and Sprint uses the original
lightning mark and promotion effects. The introduction uses matching sprite
symbols. These are temporary visual assets, not a change to feature entitlements.
Desktop quick filters occupy two rows including actions: narrower desktop widths
place the final two quick filters beside the actions on row two; wide desktop
uses all eight quick filters above the action row. Full names remain accessible
through button labels and titles; mobile retains wrapping.

The reference-layout shell now owns `ProductGuidance`, providing a first-Explore
announcement, explicit page walkthroughs, Autofill promotion, Messages & updates,
feedback-file preparation, and API-backed plan comparison. Help can reopen the
guides. First-click dismissals are versioned per user on the device; they do not
assert server-wide onboarding state. Native dialogs preserve the current page,
support Escape/close/backdrop, and restore focus. Explore's promotion returns from
plans to its parent layer. Messages opens the existing Settings alerts tab.

Jobs search sits at the right of the top header beside the Sprint action and uses the existing title
query/company autocomplete. The prominent shell action opens real Runner plans;
paid accounts see Manage Runr Sprint. Hidden Jobs stays free, with a first-use
explanation of employer-source provenance. Autofill's primary action opens the
Runr store listing in a new tab; the connection guide remains available.

No coaching marketplace, paid employer-question bank, in-app message feed or
feedback-delivery API is implied. Feedback explicitly downloads a local draft.
See the [observations, implementation and limits](../../reports/jobright-navigation-flows-2026-12-03.md).

## Profile reference reconstruction (2026-12-02)

The December owner request supersedes the October profile presentation below.
`/profile` now follows the live Jobright profile: five sticky section anchors,
privacy line, identity pills, green timeline, neutral skills, question/answer
rows, and a separate resume/LinkedIn/extension panel. Runr branding and plan
behavior remain its own. Local Inter fonts are bundled under the OFL.

`ReferenceProfileEditor` owns the 808px right drawer (816px for employment), 64px header, Update action,
sync notice, structured personal/address form, month controls, education/work
record ordering and deletion, skill tags, and country-specific employment form.
The existing Jobs completion flow still uses `ProfileEditor`; preferences remain
available through Jobs. Section saves send only that section and edited-field
markers to `/settings`; failure retains the draft and Escape restores focus.

`backend/profiles/profile_reference.py` whitelists explicit personal fields and
application answers, including multiple orientations and per-country work
authorization. These are never inferred from CVs. Explicit record/skill clears
also remain cleared in the extension profile package. The package now exposes
saved address fields and edited education/work records through its existing
intents. Legal/demographic autofill permission rules are unchanged.

Company suggestions use Runr's existing authenticated employer search. School,
major and title controls accept custom values and suggest saved records; these
do not use Jobright's proprietary suggestion service. LinkedIn Refresh uses
Runr's existing extension network sync and reports its real result or install
requirement; automatic public LinkedIn-profile enrichment is not implemented.

Evidence, verification boundaries and release instructions:
[profile reconstruction report](../../reports/profile-reference-2026-12-02.md).
Focused browser command: `node frontend/node_modules/playwright/cli.js test -c frontend/playwright.profile.config.ts`.
This uses isolated port 4187 and an E2E build; deployment packaging rebuilds with
production authentication and checks that no E2E token enters the release.

## Settings reference popup (2026-10-12)

Owner correction: Login & Security now uses compact account/security rows and
Clerk's real account-management UI. The legacy profile card, account editor,
photo-upload UI and extension settings card are removed from this popup. Support
links are removed. Coming soon uses pale yellow bordered boxes. Pricing presents
Monthly/Quarterly/Weekly offers and Free together, with a shared-feature panel;
legacy runs, workspace and runner-credit quotas are omitted. Provider/configuration
errors are replaced by customer retry messages, and public plan responses omit
product IDs and environment-variable names. Signed payment confirmation remains.

The customer navigation opens settings in a native modal over the current page.
The October 12 owner video guides its compact left menu, subscription card,
refresh/support panel, and separate instant/digest alert sections. Runr plan names
and existing pricing/Creem portal actions remain authoritative. Login & Security
retains account edits, photo upload, extension settings and account deletion.
Direct `/settings` links also open the dialog; closing returns to Jobs.

Pricing uses a shared comparison panel with adjacent paid duration offers and a
free-plan column, using prices, quotas and offer IDs from `/billing/plans`.
Existing signed checkout confirmation, promo codes and portal handling remain.
No reference-site savings percentages, testimonials or unsupported features are
invented. Desktop/mobile checks verify the selected offer's checkout payload and
failed-checkout recovery without creating a real payment.

Automatic emails, both alert sections and Email Providers are marked Coming soon.
Alert switches, frequency selections and provider connection are disabled and do
not persist preferences or invoke an email service. Preference chips use saved
profile/job preferences; Filters returns to the Jobs filter workspace.

Verification: frontend unit tests, lint/build and desktop/mobile Playwright checks
cover modal navigation retention, subscription refresh, disabled email controls,
Escape/focus restoration and screenshots. `deploy/deploy-settings-frontend.sh`
installs a separate frontend release with nginx rollback and checks public release
metadata and API readiness. No API/worker/schema change is required.

## Profile reference correction (2026-10-12)

`/profile` removes the promotional header, privacy banner and profile side card.
Profile details use the available width. Sticky section navigation highlights the
current section with Runr teal. Section edits open a compact modal right drawer
with a header Update action; Jobs completion stays in a popup.

The shared editor reads canonical CV fields: `degree_title`, `period`, `details`,
and experience `bullets`. Skills and target roles are individual removable tags,
with Add/Enter controls. Dates use month inputs and reject reversed ranges.
Education major/GPA/dates and experience job type/location/current flags now
round-trip through settings. Explicit clears remain clears. Optional application
answers are self-declared and whitelisted, never inferred from CV text.

Persisted ready CV extraction fills absent profile fields without downloading or
parsing files on page load. Changed field names are recorded in
`profile_edited_fields` so a deliberately cleared value is not restored from a CV.
The source resume can be applied explicitly for review. Upload polling reads the
existing authenticated CV status endpoint and fills the draft when ready; saves
use settings/preferences APIs. Matching still uses the saved profile.

Read-only production evidence: existing ready resumes contain canonical education
and experience records, while the old UI looked for `degree` rather than
`degree_title`. An account with parsed resume facts also had no saved profile facts.
Tests cover canonical settings round trips, older records, clear semantics, skill
names containing commas, resume defaults and desktop/mobile edit/upload/save flows.
The profile release script updates API and frontend together with rollback; no
schema migration or worker/acquisition restart is required.

## Profile completion popup revision (2026-10-11)

The Jobs quick-access profile action keeps its native modal and shared settings
editor. Completion mode now shows Personal, Education, Experience and Preferences
as separate steps with Next/Back controls; changing steps retains the draft and
leaves the Jobs URL unchanged. Fields use a softer background and repeated records
use light separators. Save and close refreshes settings/preferences and closes only
after success; a failed save leaves the draft available for retry. Resume upload
continues through the existing document endpoint. Standalone Profile tabs remain.

History: `a7295d33` introduced the profile design on August 8;
`4873b4d4` added the combined completion popup on October 8 at 17:38 Berlin time;
`21fa19f6` compacted its opener into Quick access & tools at 20:18. These commits
record Ahmed Kaddah as author and committer; Git alone cannot identify the actual
human or agent operating that identity. The documented purpose of the combined
popup was to put profile details and preferences into one flow. Before it, setup
linked to the standalone profile editor, so reverting would remove this popup.
The October 11 video supplied by the owner guides the revised visual interaction;
the reference's demographic questionnaire is outside the existing profile contract.

Validation: 193 frontend unit tests, lint/build, production build contract, 21
focused profile/backend route tests, and six desktop/mobile popup browser checks
passed. Two desktop/mobile browser checks also passed using the actual Python
profile-matching evaluator after saved skill edits. Browser checks ran against a separate preview build to avoid concurrent
changes to the shared dist folder. The broader Jobs setup test still timed out
waiting for the existing Other job functions textbox, outside this popup flow.
Browser persistence and upload checks mock the API boundary; they do not establish
live production deployment or storage/provider availability.

## Connections workspace correction (2026-10-11)

The `/refer` navigation tab is labelled Connection and has no dropdown arrow.
`ReferralsPage.jsx` defaults to a full-width connection directory with separate
name, job title, company and connection-strength columns. Independent name,
job-title and company searches combine before the 50-row rendering limit.
Add connection opens an editor with LinkedIn URL, job title, company, notes and
strength. Notes and strength persist independently in contact metadata through
the existing authenticated referral endpoints; company/title pairs retain the
existing companies contract. Editing preserves additional company records and
import provenance. Sync explicitly invalidates the directory cache.

`connectionDetails.js` separates legacy extension headlines from names where a
stored headline suffix or profile-URL-confirmed joined boundary establishes the
split; ambiguous names remain editable. Imported connected dates omit the old
Message suffix. The extension extractor now separates nested name/headline
nodes and excludes action text instead of reading the entire profile link as a
name. Extension source changes require an updated installed extension for future
syncs; the web compatibility layer immediately handles corroborated old rows.

Focused Node tests cover filtering and legacy repair. Playwright covers the
add/save payload, filters, desktop/mobile layout and screenshots. The extension
unit tests cover nested profile links without whitespace.

## Shared external job reader (2026-10-11)

`/external-jobs/:jobId?` renders the same `PersonalizedJobsPage` and
`JobsWorkspace` as recommended Jobs. Only acquisition and the list endpoint
differ: a single URL form previews extracted AI metadata in a modal right drawer;
the user confirms editable details with Save job before persistence and enrichment open the shared
reader with its existing preparation, CV review, save, report and apply actions.
Future reader changes therefore apply to both sections. Failed scraping opens
editable prefilled fields in that same drawer with matching backend character limits. Quick access & tools stays in recommended Jobs only. Unavailable
AI enrichment retains source text and offers an explicit Retry. Private imports
are reopened through the normal Jobs detail endpoint and paginated list.

Quick Apply's component, navigation and route are removed. External jobs is
blocked for links already added to this account or present in the published
catalog. A small modal popup explains either reason; no review drawer opens.
Confirmation also handles a duplicate created while the drawer was open.
External jobs is
available in the top navigation and legacy workspace menu. Desktop/mobile
Playwright coverage checks URL import, the shared reader, original employer link
and manual fallback; frontend unit tests, ESLint and production build also apply.

## Reference filter interactions (2026-10-08)

`QuickJobFilter.jsx` gives Location, Job Function, Job Type, Experience Level,
Work Model, Date Posted, Industry and Years of Experience their own Confirm
menus. These menus and the four-section `AllJobFilters.jsx` drawer share field
controls and one criteria state. Function search retains the shared category,
subheading and function taxonomy; multiple levels and workplaces no longer get
flattened by native single-select controls. Country choices use the backend's
country-name/ISO map, and multiple cities survive saved-search reloads.

Experience and annual salary have numeric and slider controls plus Open to all
actions. Selecting Open to all clears the corresponding numeric bounds, including
jobs with unknown values. Salary currency is optional and retained in saved
filters. Every selected criterion appears in removable summary chips; fields and
the complete draft have Clear actions. Confirm blocks reversed experience ranges.
The drawer traps keyboard focus, closes on Escape, and restores opening focus.

Validation: frontend unit tests, lint/build, and desktop/mobile reference-filter
and company-search Playwright tests. These are local checks; frontend and API
deployment plus authenticated live filter verification remain required.

## Profile completion and feature cards (2026-10-08)

The Jobs setup rail now keeps LinkedIn referrals (blue) and Runr Apply (violet)
visible as separate feature cards with descriptions. LinkedIn completion requires
saved imported connections or a successful sync timestamp from
`/referrals/import/status`. Apply completion requires the current browser extension
to return `sync.extension_connected: true`; opening the installation link does not
complete it. Focus/visibility refreshes statuses after setup in another tab.

The profile card opens a native modal dialog with the existing `ProfilePage`
editor in completion mode. Personal details, dated experience, education, resume
upload and preferences appear in one flow with a missing-details summary. Saves
use the existing settings/preferences APIs, preserve other fields and refresh the
rail state. Resume upload uses the existing document endpoint and clears its list
cache. Optional social links and salary are not prerequisites for completion.
Preferences failures prevent saves until Retry succeeds. The dialog supports
keyboard focus containment, Escape and return focus to its opening button.

## Profile preview removal (2026-10-08)

The Profile page no longer offers Preview profile or calls `window.print()`.
Preview placeholder wording is removed from its identity, headline hint and
unsaved-change message. Save changes, profile editing and job matching continue
to use their existing APIs. The removed action had no backend route or service;
document `preview_profile` payloads belong to CV import/rendering and remain in use.

## Company autocomplete and saved-filter sidebar (2026-10-08)

The Jobs search sits above the filter row. `CompanySearch.jsx` requests mapped
employer suggestions with a 250 ms debounce, aborts obsolete requests, and
supports arrows, Enter, Escape and pointer selection. Selecting a company resets
the filter criteria and searches its canonical ID without choosing a Job Function.
Typing title text continues to narrow a role-selected feed.

`SavedFiltersPanel.jsx` presents named saved searches with an active marker,
criteria summary, add/edit/delete controls and an unsaved-changes indicator.
The panel is visible by default on desktop and opens through Saved filters on
mobile. Saving or activating a search remembers it in the account; the next Jobs
mount restores it before requesting the feed. Editing criteria stays local until
saved. The selected sort order is included in the snapshot. The existing single
Jobs route continues to preserve list state while opening and closing postings.
See the [backend contract](../05-subsystems/personalized-jobs-and-customer-app-services.md)
for the authenticated autocomplete and activation routes and snapshot compatibility.

## Jobs account setup (2026-10-08)

The authenticated landing route and `/home` redirect to `/jobs`. The customer
Home page and its navigation entry, decorative dashboards and styles are removed.
The public marketing homepage remains a separate route on the marketing host.
`AccountSetupPanel` keeps the six setup destinations beside the job list and
posting reader. Desktop list/detail scrolling leaves the panel visible; at widths
up to 900px it becomes a compact panel above the jobs. It starts with one suggested
action and expands through a keyboard-accessible button. Descriptions appear on
hover/focus, and are visible on mobile. Cached settings and job preferences guide
the suggestion; the old fabricated completion count and checkmarks are removed.
No extra feed or company requests are made when opening a posting.

Verification: frontend unit tests, lint/build, and desktop/mobile Playwright checks
for redirects, expansion, link destinations, placement and navigation retention.

## Jobs navigation retention (2026-10-07)

The posting reader uses the company profile included in the job-detail payload.
It no longer calls the company endpoint on opening a posting, avoiding the extra
company count, up to 25 employer jobs and their profile matches. Direct links
preserve company description fields even without a logo or list card.

The list and posting detail use one optional `/jobs/:jobId?` route and a stable
Jobs error-boundary key, keeping `JobsWorkspace` mounted during posting navigation.
Loaded cards, pagination, filters and save changes remain in memory; returning
restores the list scroll position. The feed effect depends on filters, connection
and explicit Retry, not the posting ID. Opening a posting requests its details
without fetching the feed again. Direct posting links still work without selecting
a Job Function. Leaving Jobs or reloading the browser creates a new workspace.
Desktop/mobile Playwright coverage checks request counts, pagination, save changes,
browser Back, repeated posting opens, changed sort and direct links. This local
correction requires frontend deployment and live navigation verification.

## Description display correction (2026-10-07)

The Jobs reader accepts `runr_description_v1`, `runr_description_nemo_v2` and
`runr_description_nemo_v3`. Nonempty supported summary sections, including
application details, make the description displayable. Existing overview text
remains visible after a supplemental Nemo pass. Previously the reader accepted
only Nemo v2 and hid stored v3 descriptions behind its pending message.
Backend enrichment gap flags remain outside the customer payload.
The description fallback now distinguishes loading and failed detail requests from
an actually empty employer description. Compact list cards cannot establish source
absence. Detail payloads must match the selected job before merging, and company
responses are bound to the requested company to prevent stale names appearing
under another employer. These local corrections passed the seven focused reader
tests and frontend lint; live deployment verification remains outstanding.
Catalog status appears only after a Job Function is selected; the empty selection state uses its existing Job Function prompt. Failed refreshes keep existing results visible without timeout or last-verified-page banners. An initial load failure without a cached feed still offers Retry.
The list header shows only the total matching the selected filters. When the total is unavailable, it shows "Matching jobs" without a partial loaded count.
The first page computes `COUNT(*)` over the indexed role scope and already
materialized matching IDs; later pages reuse the count. A bounded process cache
keys counts by publication, user, functions, filters and visibility for 120 seconds.
Disposition changes clear the local cache. Counts can lag enrichment or changes
made through another API process by up to two minutes. Pagination never computes
a missing count; the frontend preserves the first page's total.
The enrichment worker isolates failures to persist one job's error state; its
lease permits later recovery while other jobs continue.

Scope: the Vite/React single-page app in `frontend/`. Everything here was read statically at `58a96674`. No build, test or browser session was run in Phase 2. LIVE PRODUCTION = UNKNOWN.

---

## 1. Purpose and user-facing capabilities

The frontend is Runr's customer web app plus the public marketing site. The same bundle serves both, and the hostname decides which one renders (`frontend/src/App.jsx:18`, `frontend/src/main.jsx:12`).

| Capability | Where (entry) | Backend dependency |
|---|---|---|
| Public marketing and legal pages (home, security, terms, privacy) | `frontend/src/pages/MarketingSite.jsx` | none |
| Clerk sign-in / sign-up | `frontend/src/components/ConnectionPanel.jsx` (`SignIn`/`SignUp` from `@clerk/react`) | Clerk (external) |
| Backend session bootstrap (`/auth/me`) and plan/role merge | `frontend/src/context/SessionContext.jsx` | `admin.auth.me` |
| Jobs feed from the published catalog: filters, save, hide, applied, report, company panel, improve-resume, hidden jobs | `frontend/src/components/personalized/JobsWorkspace.jsx`, `frontend/src/pages/HiddenJobsPage.jsx` | `personalized_jobs.*` |
| Career Evidence (profiles, source upload, review journey) | `frontend/src/pages/CareerProfilesPage.jsx`, `frontend/src/pages/CareerEvidencePage.jsx` | `career_profiles.*`, `evidence_items.*`, `documents.*` |
| Master CV (entries, bullets, tailor, export) | `frontend/src/pages/MasterCvPage.jsx` | `master_cv.*` |
| Document library, CV editor, CV Studio preview | `frontend/src/pages/DocumentsPage.jsx`, `frontend/src/pages/CvEditorPage.jsx`, `frontend/src/pages/CvStudioPage.jsx`, `frontend/src/pages/ArtifactsPage.jsx` | `documents.*`, `admin.settings` |
| Workspaces, Quick Apply, runs, per-job workspace | `frontend/src/pages/WorkspacesPage.jsx`, `frontend/src/pages/QuickApplyPage.jsx`, `frontend/src/pages/RunsPage.jsx`, `frontend/src/pages/RunDetailPage.jsx`, `frontend/src/pages/JobWorkspacePage.jsx` | `workspace.*`, `documents.run_generation` |
| Application tracker (board, manual add, ATS view, JD view, Gmail integration) | `frontend/src/pages/TrackerPage.jsx`, `frontend/src/hooks/useTracker.js` | `tracker.*` |
| Referrals / LinkedIn connections CSV import | `frontend/src/pages/ReferralsPage.jsx` | `tracker.referrals*`, `tracker.outreach.post` |
| Billing: Runr Pro plans, checkout, confirm, portal, quota upgrade modal | `frontend/src/pages/PricingPage.jsx`, `frontend/src/components/UpgradeModal.jsx`, `frontend/src/pages/SettingsPage.jsx` | `admin.billing*` |
| Account settings, profile photo, account deletion, job preferences | `frontend/src/pages/SettingsPage.jsx`, `frontend/src/pages/ProfilePage.jsx` | `admin.settings*`, `documents.profile_photo_upload`, `admin.account.delete`, `personalized_jobs.preferences.*` |
| Assisted Apply extension connection approval and preferences; install guide; launch dialog | `frontend/src/pages/AssistedApplyConnectionPage.jsx`, `frontend/src/pages/ApplyExtensionSetupPage.jsx`, `frontend/src/components/AssistedApplyLaunchDialog.jsx` | `assisted_apply.web.*`, `assisted_apply.packages.*`, `assisted_apply.preparations.*` |
| Product telemetry (first-party sink and optional Firebase GA) | `frontend/src/lib/analytics.js`, `frontend/src/lib/personalizedAnalytics.js` | **unregistered** `POST /analytics/events` (404; see §6, WS8-G1) |

The frontend also ships **backend CV-render code**. `frontend/scripts/render-cv-pdf.mjs` imports `frontend/src/lib/cvStudio.js` and `frontend/src/lib/cvSocialLinks.js`, and the API and worker images run it to produce PDFs (§4.3).

## 2. Owned paths and governing instructions

`frontend/**` has 205 tracked files (`git ls-tree -r --name-only 58a96674 -- frontend | wc -l`).

| Path | Files | Notes |
|---|---|---|
| `frontend/src/pages/` | 31 | 28 routed (27 lazy plus `MarketingSite`), 3 unrouted (§3.3) |
| `frontend/src/components/` | 61 | 9 top-level; `careerMemoryBuilder/` 34; `careerProfile/` 7; `personalized/` 7; `workspaces/` 4 |
| `frontend/src/lib/` | 66 | 38 modules plus 28 `*.test.js` |
| `frontend/src/hooks/` | 10 | 7 modules plus 3 `*.test.js` |
| `frontend/src/context/` | 2 | `SessionContext.jsx`, `ThemeContext.jsx` |
| `frontend/src/data/` | 4 | taxonomies, `mockData.js`, `masterCvFixture.js` |
| `frontend/src/` root | 5 | `App.jsx`, `main.jsx`, `styles.css`, `marketing.css`, and `assets/company-enrichment-team.svg` |
| `frontend/e2e/` | 4 | Playwright specs (1 stale) |
| `frontend/scripts/` | 5 | build metadata, e2e server, production-build test, CV PDF renderer, RC-030 walkthrough |
| `frontend/screenshots/` and root `*.png` | 2 + 7 | committed screenshots (repository-artifact residue; WS-11 inventories) |
| Config | 8 | `package.json`, `package-lock.json`, `vite.config.js`, `eslint.config.js`, `playwright.config.ts`, `postcss.config.js`, `tailwind.config.js`, `index.html` |

**Governing instructions and existing docs:**
- Root `AGENTS.md` has no frontend-specific rules (grep for "frontend" finds no match).
- [docs/deployment/render.md](../../deployment/render.md): frontend static service and the `VITE_API_BASE_URL`/`VITE_API_EXTERNAL_HOSTNAME` preview derivation. I checked these against `render.yaml:15-22` and `frontend/src/lib/api.js:47-63`, and they match. Its example domain is `app.example.com`.
- [docs/PERSONALIZED_JOBS_PREVIEW.md](../../PERSONALIZED_JOBS_PREVIEW.md) describes the Jobs slice as "frontend-only" behind `VITE_PERSONALIZED_JOBS_EXPERIENCE`. This is **partly outdated**: `render.yaml:33-34` sets `VITE_PERSONALIZED_JOBS_DATA_MODE=real`, and `/jobs` reads `/personalized-jobs`.
- [docs/personalized_jobs_contracts.md](../../personalized_jobs_contracts.md) and [docs/phase-c-feed-performance-security.md](../../phase-c-feed-performance-security.md) are Jobs API contracts. They are owned by WS-4/WS-11 and were not re-verified here.
- [docs/runr-analytics-spec.md](../../runr-analytics-spec.md) (L312) proposes an "optional `POST /analytics/events`" endpoint. The endpoint is **not registered** at baseline (N-1).
- Cross-workstream docs:
  - [backend-api.md](backend-api.md) (WS-1): route registry.
  - [security-and-auth.md](security-and-auth.md) (WS-6): Clerk JWT verification.
  - [billing-and-creem.md](../05-subsystems/billing-and-creem.md) (WS-6).
  - [assisted-apply.md](../05-subsystems/assisted-apply.md) (WS-9).
  - [personalized-jobs-and-customer-app-services.md](../05-subsystems/personalized-jobs-and-customer-app-services.md) and [career-profiles-and-documents.md](../05-subsystems/career-profiles-and-documents.md) (WS-4).
  - [render.md](../02-deployment/render.md) and [ci-cd.md](../02-deployment/ci-cd.md) (WS-7).
  - [retired-features.md](../06-history-and-provenance/retired-features.md) (WS-11).

## 3. Entry points and routes

### 3.1 Build and tooling

| Item | Fact (file:line) |
|---|---|
| Runtime deps | `react`/`react-dom` ^18.3.1, `react-router-dom` ^6.30.1, `@clerk/react` ^6.6.4, `recharts` ^3.8.1, `@tansuasici/country-state-city` (`frontend/package.json`) |
| Dev deps | `vite` ^5.4.19, `@vitejs/plugin-react`, `eslint` ^9 with `eslint-plugin-react-hooks`, `tailwindcss` ^3, `postcss`, `autoprefixer`, `playwright` ^1.60 |
| Scripts | `dev`=vite; `test`=`node --test "src/**/*.test.js"`; `check`=test, then `eslint src --max-warnings=0`, then `vite build`; `build`=`node scripts/write-release-metadata.mjs && vite build`; `test:production-build`; `test:e2e`=`playwright test` |
| Vite | `frontend/vite.config.js:31-47`: dev server `127.0.0.1:4173`, proxies `/v1` and `/health` to `127.0.0.1:8000`. The plugin `emit-production-jobs-build-config` (L18-29) writes `dist/runr-build-config.json` `{jobs:{dataMode, replaceLegacyJobsNav}}` |
| Release metadata | `frontend/scripts/write-release-metadata.mjs` writes `public/runr-release.json` (`runr.release.v1`, service `frontend`, branch/commit/contract version) |
| ESLint | `frontend/eslint.config.js`: only `no-undef` is enforced; `react-hooks/exhaustive-deps` is off; ignores `dist/**` |
| `node --test` | 31 co-located `frontend/src/**/*.test.js`, plus `frontend/scripts/production-build.test.mjs`, which asserts the built config is `{dataMode:"real", replaceLegacyJobsNav:true}` |
| Playwright | `frontend/playwright.config.ts`: `testDir ./e2e`, projects `desktop-chromium` (1280x900) and `mobile-chromium` (390x844). `webServer` = `node scripts/serve-production-e2e.mjs`, which builds with `VITE_E2E_AUTH=1`, `VITE_E2E_ADMIN=1`, Jobs real mode, then runs `vite preview` on 4173 |
| Firebase | `frontend/src/lib/analytics.js:66-70` dynamically imports `firebase/app` and `firebase/analytics`. `firebase` is **not declared** in `frontend/package.json`, but `node_modules/firebase` exists in `frontend/package-lock.json` (WS8-G3) |

**Env var names** (names only; `frontend/.env.local` is local and was not read):
- Build-time client env:
  - `VITE_API_BASE_URL` and `VITE_API_EXTERNAL_HOSTNAME` (`frontend/src/lib/api.js:47-63`; fallback `/v1`).
  - `VITE_CLERK_PUBLISHABLE_KEY` (`frontend/src/main.jsx:10`).
  - `VITE_PERSONALIZED_JOBS_EXPERIENCE`, `VITE_PERSONALIZED_JOBS_DATA_MODE` and `VITE_REPLACE_LEGACY_JOBS_NAV` (`frontend/src/lib/personalizedJobsConfig.js`, `frontend/vite.config.js:8-16`).
  - `VITE_ENABLE_ASSISTED_APPLY_PREPARATION` (`frontend/src/lib/assistedApplyPreparation.js:10`; only the literal `"true"` enables it).
  - `VITE_FIREBASE_API_KEY`, `VITE_FIREBASE_AUTH_DOMAIN`, `VITE_FIREBASE_PROJECT_ID`, `VITE_FIREBASE_STORAGE_BUCKET`, `VITE_FIREBASE_MESSAGING_SENDER_ID`, `VITE_FIREBASE_APP_ID` and `VITE_FIREBASE_MEASUREMENT_ID` (`frontend/src/lib/analytics.js:2-10`).
  - Test-only: `VITE_E2E_AUTH` (`frontend/src/App.jsx:44`) and `VITE_E2E_ADMIN` (`frontend/src/context/SessionContext.jsx:18`).
- Node scripts:
  - `RUNR_RELEASE_BRANCH`, `RUNR_RELEASE_COMMIT`, `RUNR_RELEASE_CONTRACT_VERSION`, `RENDER_GIT_BRANCH` and `RENDER_GIT_COMMIT` (write-release-metadata).
  - `PLAYWRIGHT_BASE_URL` and `CI` (playwright config).
  - `CV_PDF_BROWSER_EXECUTABLE`, `CHROME_PATH` and `EDGE_PATH` (`frontend/scripts/render-cv-pdf.mjs:47-49`).
  - `RC030_UI_URL`, `RC030_API_URL`, `RC030_USER_TOKEN` and `RC030_ADMIN_TOKEN` (`frontend/scripts/rc030_local_browser_check.mjs:3-6`).
- Render sets `VITE_API_BASE_URL`, `VITE_API_EXTERNAL_HOSTNAME` (fromService), `VITE_CLERK_PUBLISHABLE_KEY` (sync:false), `RUNR_RELEASE_BRANCH`, `RUNR_RELEASE_CONTRACT_VERSION`, the three Jobs flags and `VITE_ENABLE_ASSISTED_APPLY_PREPARATION` (sync:false) (`render.yaml:15-39`). **No `VITE_FIREBASE_*` keys are set**, so in a Render build Firebase analytics resolves to `null` (`frontend/src/lib/analytics.js:145-148`).

### 3.2 Bootstrap

`frontend/src/main.jsx:50-67` picks one of four render paths:
1. `VITE_E2E_AUTH=1`: `ClerkProvider` with a dummy test key, then `BrowserTestSessionProvider`, which sets a fixed `e2e-user` and token `e2e-token`.
2. Clerk key present: `ClerkProvider afterSignOutUrl="/sign-in"`, then `AppFrame` (`BrowserRouter` › `ThemeProvider` › `App`).
3. No key, on a public marketing path (not `app.userunr.com`): `AppFrame` without Clerk.
4. Otherwise: the "Clerk Configuration Missing" message.

`App` wraps `AppRoutes` in `SessionProvider` (`frontend/src/App.jsx:313-320`).

### 3.3 Router table

**Top level: `AppRoutes`** (`frontend/src/App.jsx:289-311`)

| Path | Host condition | Element | Guard |
|---|---|---|---|
| `/` | `app.userunr.com` | `ProtectedAppRoute` | Clerk signed-in |
| `/` | any other host | `MarketingSite page="home"` | public |
| `/how-it-works` | other host | redirect `/#how-it-works` | public |
| `/pricing` | other host | redirect `/#pricing` | public (**shadows the in-app `/pricing`**, WS8-G2) |
| `/security`, `/terms`, `/terms-and-conditions`, `/user-agreement`, `/privacy` | other host | `MarketingSite` (security/terms/privacy) | public |
| `/sign-in/*`, `/sign-up/*` | any | `PublicAuthRoute` → `ConnectionPanel` | Clerk `Show when="signed-out"`, else redirect `/` |
| `*` | any | `ProtectedAppRoute` | `Show when="signed-in"` with fallback `RedirectToSignIn`; bypassed when `VITE_E2E_AUTH=1` (L270-277) |

**Guards inside `ProtectedAppRoute` → `AuthenticatedApp`** (`frontend/src/App.jsx:167-268`):
- Any `/admin` or `/admin/*` path redirects to `/` (L208-212). This is admin-retirement residue guarding.
- Pages render only when `hasAuthenticatedSession(status, user)` holds, which requires a successful `/auth/me`. Otherwise `BackendConnectionPanel` ("Runr is temporarily unavailable" plus Retry) renders.
- Each route sits inside `RouteErrorBoundary` and `Suspense`.
- "Jobs flag" below means `personalizedJobsExperienceEnabled`.

**App routes** (`frontend/src/App.jsx:221-259`)

| Route | Component / behaviour | Line |
|---|---|---|
| `/` | `HomePage` (reachable only where the top-level `/` is not marketing, i.e. `app.userunr.com`) | 221 |
| `/home` | redirect `/` | 222 |
| `/onboarding` | `PersonalizedOnboardingPage` if Jobs flag and data mode ≠ real; else redirect `/jobs` (**Render config = real, so it redirects**) | 223 |
| `/jobs` | `PersonalizedJobsPage` (renders `JobsWorkspace`) if Jobs flag; else `/` | 224 |
| `/matches` | redirect `/jobs` | 225 |
| `/jobs/hidden` | `HiddenJobsPage` (Jobs flag) | 226 |
| `/jobs/:jobId` | `PersonalizedJobDetailPage` (Jobs flag) | 227 |
| `/career-profiles` | redirect `/career-evidence` | 228 |
| `/dashboard` | **redirect `/jobs`** (the old Dashboard page was removed in `dd47acf9`) | 229 |
| `/workspaces` | `WorkspacesPage` | 230 |
| `/quick-apply` | `QuickApplyPage` | 231 |
| `/runs`, `/runs/:runId` | `RunsPage`, `RunDetailPage` | 232-233 |
| `/job-workspaces/:runId/:jobId` | `JobWorkspacePage` | 234 |
| `/review-queue` | redirect `/tracker` | 235 |
| `/tracker` | `TrackerPage` | 236 |
| `/tracker/:reviewId/ats` | `TrackerAtsPage` | 237 |
| `/tracker/job-descriptions/:reviewId` | `JobDescriptionPage` | 238 |
| `/documents/assets/:assetId/edit` | `CvEditorPage` | 239 |
| `/documents` | `DocumentsPage` | 240 |
| `/master-cv` | `MasterCvPage` | 241 |
| `/career-assets` | `ArtifactsPage` (imported as `CareerAssetsPage`) | 242 |
| `/career-evidence` | `CareerProfilesPage` | 243 |
| `/career-evidence/:profileId` | `CareerEvidencePage` | 244 |
| `/career-memory`, `/career-memory/guide`, `/documents/ai-canvas-guide` | redirect `/career-evidence` | 245-247 |
| `/cv-studio` | `CvStudioPage` | 248 |
| `/artifacts` | redirect `/career-assets` | 249 |
| `/referrals`, `/refer` | `ReferralsPage` | 250, 252 |
| `/services` | redirect `/refer` | 251 |
| `/referrals/linkedin-csv-guide` | `LinkedInConnectionsGuidePage` | 253 |
| `/settings` | `SettingsPage` | 254 |
| `/profile` | `ProfilePage` | 255 |
| `/settings/assisted-apply` | `AssistedApplyConnectionPage` | 256 |
| `/apply-extension` | `ApplyExtensionSetupPage` | 257 |
| `/pricing` | `PricingPage` (effectively only on `app.userunr.com`; WS8-G2) | 258 |
| `*` | redirect `/` | 259 |

**Unrouted pages** (no import found by `git grep`):
- `frontend/src/pages/ReviewQueuePage.jsx` (1,233 lines; `/review-queue` redirects instead)
- `frontend/src/pages/CareerUrlDiscoveryPage.jsx`
- `frontend/src/pages/DocumentAICanvasGuidePage.jsx`

**Navigation:** `frontend/src/components/AppShell.jsx` defines the sidebar nav: when the personalized Jobs experience is on, `personalizedNavItems` is the legacy sidebar with a Jobs entry (Workspaces, Jobs, Quick Apply, Runs, Tracker, Career Assets, Referrals, Account, Pricing); otherwise it is the legacy sidebar unchanged. When `retireLegacyJobsNavigation` (`VITE_REPLACE_LEGACY_JOBS_NAV` plus real Jobs data mode, set for production/e2e builds) is on, `userNavItems` filters the legacy `Workspaces` and `Runs` entries out of the rendered sidebar; the admin/administrator distinction was removed from this map by commit `4dcdda39`, so the filtered list is what every authenticated user sees. `frontend/src/lib/routeParents.js` maps child routes to parents.

### 3.4 Module summary (lib 66, components 61, hooks 10)

| Module group | Files | Role |
|---|---|---|
| API and session | `frontend/src/lib/api.js`, `frontend/src/lib/sessionState.js`, `frontend/src/hooks/useApiResource.js`, `frontend/src/hooks/apiResourceCache.js`, `frontend/src/lib/deployVersion.js` | fetch client, session state machine, cached resource hook, release-version check |
| Telemetry | `frontend/src/lib/analytics.js`, `frontend/src/lib/personalizedAnalytics.js`, `frontend/src/lib/personalizedAnalyticsPayload.js` | first-party sink and Firebase (§5.5) |
| Jobs | `frontend/src/lib/personalizedJobs.js`, `frontend/src/lib/personalizedJobsApi.js`, `frontend/src/lib/personalizedJobsConfig.js`, `frontend/src/lib/personalizedJobIntelligence.js`, `frontend/src/lib/personalizedOnboarding.js`, `frontend/src/lib/personalizedPreviewState.js`, `frontend/src/lib/postOnboardingOffer.js`, `frontend/src/data/jobSearchTaxonomy.js`, `frontend/src/data/jobMoreFilterTaxonomy.js`, `frontend/src/components/personalized/` | feed normalization, flags, filters, synthetic preview data, offer logic |
| Career evidence / memory | `frontend/src/lib/careerEvidenceFlow.js`, `frontend/src/lib/careerMemoryBuilder.js`, `frontend/src/lib/careerMemoryWorkspace.js`, `frontend/src/lib/careerProfileSources.js`, `frontend/src/lib/sourceProcessingPolling.js`, `frontend/src/components/careerMemoryBuilder/` (34), `frontend/src/components/careerProfile/` (7) | evidence journey UI |
| CV / documents | `frontend/src/lib/cvStudio.js`, `frontend/src/lib/cvSocialLinks.js`, `frontend/src/lib/cvUpload.js`, `frontend/src/lib/masterCv.js`, `frontend/src/lib/cvFeatureShowcase.js`, `frontend/src/components/CvExportPreview.jsx`, `frontend/src/components/workspaces/` | CV HTML building (shared with backend PDF render), upload, master CV model |
| Workspaces / runs | `frontend/src/hooks/useWorkspaceRunActions.js`, `frontend/src/hooks/useWorkspaceCvAssets.js`, `frontend/src/hooks/workspaceCvAssetState.js`, `frontend/src/hooks/useWorkspaceCityOptions.js`, `frontend/src/lib/runProgressFocus.js`, `frontend/src/lib/locationOptions.js` | run creation, CV asset binding |
| Tracker / referrals | `frontend/src/hooks/useTracker.js`, `frontend/src/lib/trackerLoading.js`, `frontend/src/lib/trackerDescription.js`, `frontend/src/lib/trackerAssistedApply.js`, `frontend/src/lib/peopleDiscovery.js`, `frontend/src/lib/linkedinSync.js` | board state, Gmail integration, referral discovery |
| Assisted Apply | `frontend/src/lib/assistedApplyConnection.js`, `frontend/src/lib/assistedApplyDocuments.js`, `frontend/src/lib/assistedApplyLaunch.js`, `frontend/src/lib/assistedApplyPreparation.js`, `frontend/src/lib/supportedAssistedApplyUrl.js` | connection-request approval, package/preparation payloads, supported-URL gate |
| Misc | `frontend/src/lib/formatters.js`, `frontend/src/lib/auth.js`, `frontend/src/lib/routeParents.js`, `frontend/src/context/ThemeContext.jsx`, `frontend/src/data/mockData.js` | formatting, `isAdminUser` (unused), theme |

**No import found (static grep, possibly dead):**
- Components: `EvidenceStatus`, `PagePlaceholder`, `CareerMemoryBuilder`, `CVBulletSuggestionsPanel`, `EvidenceRecommendationPanel`, `SourceTextReviewPanel`, `JobCard`, `PostOnboardingProOffer`, `PreviewUpgradeModal`, `ProvenanceTag`.
- Libs imported only by tests: `assistedApplyLaunch`, `auth`, `personalizedJobIntelligence`, `sourceProcessingPolling`, `trackerAssistedApply`, `masterCvFixture` (WS8-G4).

## 4. Inputs, outputs, storage and dependencies

### 4.1 API client (`frontend/src/lib/api.js`)

- **Base URL.** `resolveDefaultApiBaseUrl` (L47-63) tries `VITE_API_BASE_URL` first, then `https://${VITE_API_EXTERNAL_HOSTNAME}/v1`, then `/v1`. It rejects unresolved `${...}` placeholders. A user override is persisted in `localStorage` `runr.api.baseUrl` (L3-5, L69-86).
- **Auth.** `SessionContext.getAccessToken` calls Clerk `getToken({ template: "runr_backend" })` (`frontend/src/lib/api.js:8`, `frontend/src/context/SessionContext.jsx:117-122`). `apiRequest` (L485-592) sends `Authorization: Bearer`, but never on absolute URLs such as signed R2/S3 object URLs (L500-505).
- **Request handling.** JSON bodies are serialized unless the body is `FormData` or a blob. `timeoutMs` uses an `AbortController`.
- **Errors.** Errors normalize to `{status, code, details, payload}` (L409-429). A `402` with `error:"quota_exceeded"` dispatches the `runr:quota-exceeded` window event, which `UpgradeModalHost` catches (`frontend/src/App.jsx:97-120`).
- **Retries.** `apiRequestWithRetry` (L460-483) retries on 408/429/502/503/504 and network TypeErrors, up to 5 retries and 30 s total. A duplicate unexported `legacyApiRequestWithRetry` (L146-200, "retained from the bad merge") is dead code.
- **Diagnostics.** Requests taking ≥5 s, and failed requests, are logged to the console and then POSTed with a raw `fetch` to `/analytics/events` (L243-281). The payload uses path shapes with ids redacted (`diagnosticPathShape`, L220-230). The call is fire-and-forget (`.catch(() => {})`), and the path is excluded to avoid loops (L245).

### 4.2 Frontend call → registered route name

Route names come from `backend/api/routes/*.py` `register_routes`, dispatched via `backend/api/server.py` `_dispatch_route` (L8929-8940). An unmatched path gets `404 not_found "Route not found."` (for example the POST branch around L9236-9251). Prefix routes can be shared by several registrations; which handler actually answers is WS-1's concern ([backend-api.md](backend-api.md)). All paths are relative to `/v1`.

| Frontend path(s) (method) | Caller(s) | Registered name (file:line) |
|---|---|---|
| `/auth/me` GET | `frontend/src/context/SessionContext.jsx:167,209` | `admin.auth.me` (`backend/api/routes/admin.py:25`) |
| `/billing/plans` GET | `PricingPage.jsx:66`, `PostOnboardingProOffer.jsx:257` | `admin.billing.plans` (admin.py:24, no auth) |
| `/billing/subscription` GET | `PricingPage.jsx:76`, `SettingsPage.jsx:576`, `ProfilePage.jsx` | `admin.billing` prefix (admin.py:26) |
| `/billing/checkout`, `/billing/checkout/confirm`, `/billing/portal` POST | `PricingPage.jsx:137,184,206`, `UpgradeModal.jsx:61`, `SettingsPage.jsx:695`, `PostOnboardingProOffer.jsx:356` | `admin.billing.post` prefix (admin.py:30) |
| `/settings` GET / PUT | Settings, CvStudio, Artifacts, CareerEvidence, QuickApply, Workspaces, Profile | `admin.settings` / `admin.settings.put` (admin.py:28,31) |
| `/account` DELETE | `SettingsPage.jsx:711` | `admin.account.delete` (admin.py:32) |
| `/personalized-jobs?…` GET, `/personalized-jobs/{id}` GET | `JobsWorkspace.jsx` | `personalized_jobs.read` / `personalized_jobs.job.read` (`backend/api/routes/acquisition_catalog.py:10,20`) |
| `/personalized-jobs/{id}/{save,hide,restore,applied,report,improve-resume}` POST; `/save` DELETE | `JobsWorkspace.jsx:493-576`, `HiddenJobsPage.jsx:38,50` | `personalized_jobs.job.action` / `.job.delete` (acquisition_catalog.py:21-22) |
| `/personalized-jobs/saved-search` PUT, `/hidden` GET, `/companies/{id}` GET, `/preferences` GET/PUT | JobsWorkspace, HiddenJobsPage, ProfilePage | `personalized_jobs.saved_search.write`, `.hidden.read`, `.company.read_prefix`, `.preferences.*` (acquisition_catalog.py:11-19) |
| `/documents?…`, `/documents/assets/{id}`, `/documents/upload`, `/documents/bulk-export` | Documents, Artifacts, CareerEvidence, CareerProfiles, CvEditor, QuickApply, Workspaces, Onboarding, `CareerProfileSourceSelector.jsx` | `documents.documents{,.post,.put,.delete}` prefix (`backend/api/routes/documents.py:80-87`) |
| `/cv-upload` POST | `frontend/src/lib/cvUpload.js:32` | `documents.cv_upload` (documents.py:82) |
| `/profile-photo-upload` POST (URL via `resolvePath`) | `SettingsPage.jsx` | `documents.profile_photo_upload` (documents.py:83) |
| `/master-cv`, `/master-cv/{entries,bullets/{id},tailor,export}` | `MasterCvPage.jsx` | `master_cv.*` (`backend/api/routes/master_cv.py:32-43`) |
| `/career-profiles`, `/career-profiles/{id}` | CareerProfilesPage, CareerEvidencePage | `career_profiles.*` (`backend/api/routes/career_profiles.py:25-33`) |
| `/evidence-items/{next-review,ready-actions,journey-state}` GET; `/{review-action,confirm-inspect,answer-enrich,skip-question}` POST | `CareerEvidencePage.jsx` | `evidence_items.*` exact (`backend/api/routes/evidence_items.py:46-63`) |
| `/evidence-items/{process-sources,generate,migrate}` POST, `/evidence-items`, `/outputs` GET | CareerEvidencePage, `FactGroundedMemoryWorkspace.jsx` | `evidence_items.get/post` prefix (evidence_items.py:66-67); handled at evidence_items.py:254,319,358,437 |
| `/evidence-items/questions` GET | `EvidenceQuestions.jsx:18` | `evidence_questions.get` (`backend/api/routes/evidence_questions.py:28`) |
| `/tracker?view=board`, `/tracker/{id}`, `/tracker/manual`, `/tracker/bulk`, `/tracker/email-integration{,/sync,/google/start,/detections/*}` | `useTracker.js`, `trackerLoading.js`, TrackerPage, TrackerAtsPage, JobDescriptionPage, ReferralsPage | `tracker.tracker{,.post,.put,.delete}` prefix (`backend/api/routes/tracker.py:31-42`); OAuth callback `tracker.google.callback` (tracker.py:29, backend-to-browser) |
| `/referrals?…`, `/referrals/{import,import/status,outreach-status,outreach-statuses}` | `ReferralsPage.jsx` | `tracker.referrals{,.post,.put,.delete}` (tracker.py:30,35,39,41) |
| `/workspaces?…`, `/workspaces/{id}`, `/workspaces/{id}/schedule` | Workspaces, Artifacts, CareerProfiles, QuickApply, `WorkspaceSchedule.jsx` | `workspace.workspaces{,.post,.put,.delete}` (`backend/api/routes/workspace.py:23,34,41,44`) |
| `/workspace-builder/{catalog,source-validation}` | QuickApply, Workspaces, `useWorkspaceRunActions.js:88` | `workspace.builder{,.post}` (workspace.py:24,36) |
| `/runs` POST, `/runs/{id}` GET, `/runs/{id}/{cancel,customer-view}` | `useWorkspaceRunActions.js:155`, RunsPage, RunDetailPage | `workspace.runs{,.post}` (workspace.py:29,38). `runs` prefixes are also registered by `documents.run_generation` (documents.py:85) and `tracker.people_discovery{,.post}` (tracker.py:33,37) |
| `/quick-apply/runs` POST | `QuickApplyPage.jsx` | `workspace.quick_apply` (workspace.py:35) |
| `/assisted-apply/connection[?request_id]` GET | `AssistedApplyConnectionPage.jsx:135` via `assistedApplyConnection.js:107-112` | `assisted_apply.web.connection.get` (`backend/api/routes/assisted_apply.py:67`) |
| `/assisted-apply/connection-requests/{id}/{approve,reject}` POST | AssistedApplyConnectionPage `:153,177` | `assisted_apply.web.connection_requests.action` (assisted_apply.py:74) |
| `/assisted-apply/preferences` PUT | AssistedApplyConnectionPage `:197` | `assisted_apply.web.preferences.update` (assisted_apply.py:81) |
| `/assisted-apply/packages/{prepare,launch}` POST | `AssistedApplyLaunchDialog.jsx:84,93` | `assisted_apply.packages.{prepare,launch}` (`backend/api/routes/assisted_apply_packages.py:38,45`) |
| `/assisted-apply/preparations` POST, `/{id}` | `AssistedApplyLaunchDialog.jsx:97` | `assisted_apply.preparations.{create,read,action}` (`backend/api/routes/assisted_apply_preparations.py:19-21`) |
| Unrouted pages only: `/review-queue`, `/runs/{id}/reviews`, `/outreach/*-draft` (ReviewQueuePage); `/career-url-discovery/run` (CareerUrlDiscoveryPage) | — | `workspace.review_queue`, `tracker.outreach.post`, `workspace.career_url_discovery` (registered; the callers are unreachable UI) |
| **`/analytics/events` POST** | `frontend/src/lib/analytics.js:125`, `frontend/src/lib/api.js:267` | **UNREGISTERED → 404, errors swallowed (N-1)**. The handler body in `backend/api/routes/admin.py` (~L239) is not in `register_routes` (admin.py:23-33) |

### 4.3 CV render files shared with backend images

`render.yaml` lists the same five `frontend/` files in the `buildFilter` of both the API (L60-64) and the worker (L176-180):
- `frontend/package.json`
- `frontend/package-lock.json`
- `frontend/scripts/render-cv-pdf.mjs`
- `frontend/src/lib/cvStudio.js`
- `frontend/src/lib/cvSocialLinks.js`

Consumers:
- `Dockerfile.api:56-58` and `Dockerfile.worker:55-57` COPY them.
- `backend/capabilities/tailored_documents/rendering.py:1350` invokes `render-cv-pdf.mjs`. That script imports `buildCvStudioHtml`/`buildWorkspacePreviewState` from `cvStudio.js` and renders via Playwright chromium.
- `backend/deployment/release_contract.py:22-24` pins the same paths.

**Consequence:** edits to `cvStudio.js` or `cvSocialLinks.js` redeploy and change the API and worker (WS-7 owns `render.yaml`; WS-4 owns rendering).

### 4.4 Browser storage

- `localStorage`: `runr.api.baseUrl`, plus the `runr.personalizedJobs.*` keys onboarding, dispositions, upgradeDismissals and postOnboardingOffer (`frontend/src/lib/personalizedJobs.js:15-18`).
- No other persistent client store was found.

### 4.5 Static hosting

- `render.yaml:1-43` defines `runr-frontend`: runtime static, `rootDir frontend`, `npm ci && npm run build`, publish `./dist`, `buildFilter` [`frontend/**`, `render.yaml`], `autoDeployTrigger: commit`, `domains: [userunr.com]`, SPA rewrite `/*` to `/index.html`.
- The API CORS value includes `app.userunr.com` and the onrender frontend origin (`render.yaml:99`).
- `app.userunr.com` is hard-coded in `frontend/src/App.jsx:18`, `frontend/src/main.jsx:12` and `frontend/src/pages/MarketingSite.jsx:94`, but it does not appear in the frontend `domains` (WS8-G6; WS-7 owns this).

## 5. Important call/data flows

### 5.1 Sign-in and session

1. An unauthenticated visitor on a protected path gets `ProtectedAppRoute`, whose Clerk `Show` fallback is `RedirectToSignIn` (`frontend/src/App.jsx:270-277`). `/sign-in/*` renders `ConnectionPanel` (`SignIn`, `signUpUrl="/sign-up"`).
2. Once signed in, `SessionProvider.refreshSession` (`frontend/src/context/SessionContext.jsx:147-194`) calls `apiRequest(apiBaseUrl, getAccessToken, "/auth/me")`.
3. `mergeSessionUser` (L50-79) merges backend user fields with Clerk `publicMetadata` `plan_id`/`role`; Clerk metadata wins for role.
4. On success it sets status `connected`, calls `identify(userId)` and logs `session_started`, which goes to the 404 sink. On failure `getSessionRefreshErrorState` (`frontend/src/lib/sessionState.js`) keeps the previous user if there was one; otherwise `BackendConnectionPanel` shows.
5. `disconnect` calls Clerk `signOut({redirectUrl:"/sign-in"})` (L233-242).
6. Marketing CTAs link to `https://app.userunr.com${path}` (`frontend/src/pages/MarketingSite.jsx:94`).

### 5.2 Onboarding and profile

- With the Render config (Jobs real mode), `/onboarding` redirects to `/jobs` (`frontend/src/App.jsx:223`). `PersonalizedOnboardingPage` (CV pick via `/documents?asset_kind=workspace_cv`, extraction and showcase events) is therefore reachable only in synthetic mode.
- Profile and preferences: `ProfilePage.jsx` reads `/settings`, `/billing/subscription` and `/personalized-jobs/preferences`. `SettingsPage.jsx` handles settings PUT, photo upload, billing portal and account DELETE.

### 5.3 CV, Master CV and documents

- **Master CV:** `MasterCvPage.jsx` does GET/PUT `/master-cv`, entry and bullet CRUD, `/master-cv/tailor`, and `/master-cv/export?format=`. The model helpers are in `frontend/src/lib/masterCv.js`.
- **Upload:** `lib/cvUpload.js` POSTs `/cv-upload`. Document pages upload via `/documents/upload?…` and edit assets at `/documents/assets/{id}` (`CvEditorPage.jsx`).
- **Preview and PDF:** `CvStudioPage`/`CvExportPreview` build HTML from `cvStudio.js` in the browser. The backend renders the same HTML to PDF (§4.3).
- **Career Evidence:** `CareerProfilesPage` creates or selects a profile. `CareerEvidencePage` uploads sources, POSTs `/evidence-items/process-sources`, then loops `next-review`/`ready-actions`/`journey-state` with review actions.

### 5.4 Jobs feed

`/jobs` → `PersonalizedJobsPage` → `JobsWorkspace.jsx`:
- GET `/personalized-jobs?<filters>`, with filters built from `frontend/src/data/jobSearchTaxonomy.js` and `jobMoreFilterTaxonomy.js`, normalized by `personalizedJobsApi.js`.
- Detail: `/personalized-jobs/{id}`, company panel `/personalized-jobs/companies/{company_id}`.
- Actions: save/unsave, hide/restore, applied, report, improve-resume; saved search PUT.
- Personalized events are emitted through `logPersonalizedEvent` (§5.5).
- `/jobs/hidden` → `HiddenJobsPage` (`/personalized-jobs/hidden?limit=100`).
- `AuthenticatedApp` preloads the Jobs chunks on idle (`frontend/src/App.jsx:174-190`).
- Catalog origin is out of scope here: the WS-12 data-flow doc and WS-4 own it.
- **U10:** no signed-in visual verification of real `/jobs` payloads exists (the handoff says so).

**Jobs first-content performance contract (T54):**
- The initial feed request fires immediately once the session connects (no debounce); subsequent filter edits are debounced 150 ms. It stays bounded to `limit=25` plus cursor pagination and carries a 20 s timeout (`JOBS_FEED_TIMEOUT_MS`), with `AbortController` cancellation on effect cleanup, so a hung request ends in a retryable failure state instead of an indefinite spinner (`JobsWorkspace.jsx`).
- A refresh (filters, retry) no longer clears an already loaded feed: stale results stay visible under a `refreshing` catalog banner ("Updating results with the latest catalog…"), and a failed refresh keeps the last verified page with a retry control instead of blanking the list.
- The selected-job detail request is deduplicated per job id per page load; a request aborted before settling stays retryable on the next trigger.
- Privacy-safe phase marks are recorded on the Performance timeline by `markJobsPhase` (`frontend/src/lib/api.js`) as `runr-jobs:<phase>` entries with `{route:"/jobs", phase, deviceClass, mode, revision}` labels (no user data, query text, or payload content): `session-connected` (`SessionContext.jsx`, cold), `route-chunk` (`App.jsx`), `route-mounted`, `feed-request-start`, `feed-request-end` (with `durationMs` and the server `timings.total_ms`), `useful-render` (first verified card page / truthful empty state / retryable failure), and `interactive`. `useful-render` is the useful-readiness metric; document `load` is not readiness.

### 5.5 Telemetry (N-1, U7)

- `logEvent(name, props)` (`frontend/src/lib/analytics.js:171-191`) has two outputs:
  - (a) If a first-party sink is configured (`SessionContext.jsx:145` and test provider L42), it calls `request("/analytics/events", {POST, body:{event_name, source:"frontend_first_party", route, payload: sanitizeFirstPartyProperties(props)}})` with `.catch(() => undefined)` (L112-133). The allowlist is 41 keys (L22-64): no free text, strings trimmed to 160 chars.
  - (b) If all four required `VITE_FIREBASE_*` values are set, it calls Firebase `logEvent`; otherwise it only does a `console.debug` in DEV.
- Callers:
  - `page_view` on every authenticated navigation (`frontend/src/App.jsx:192-206`) and `session_started` (`SessionContext.jsx:134`).
  - About 30 `logPersonalizedEvent` names across 11 files: `jobs_feed_viewed`, `jobs_filter_changed`, `apply_link_opened`, `job_relevance_feedback`, `onboarding_*`, `cv_feature_showcase_*`, `post_onboarding_*`, `upgrade_cta_clicked`, `upgrade_prompt_dismissed`, `application_preparation_*`, `application_marked_applied`.
- `personalizedAnalyticsPayload.js` maps the context to `route`, `feature_key`, `job_preview_id`, `filter_name`, `onboarding_step`, `data_mode` (default `"synthetic"`), optional `job_id`, `job_count`, `filter_count`, scene/offer/timing fields and `feedback_reason_code`. `user_id` from `page_view`/`session_started` is **dropped** by the first-party allowlist but **would reach Firebase** (identify and `setUserProperties`) if it were configured.
- API diagnostics (§4.1) POST the same endpoint with `source:"frontend_api_request_diagnostic"`.
- **Destination at baseline:** every one of these POSTs gets 404, and the browser ignores the failures. No event reaches `analytics_events` from the frontend. Worker-side `emit_event` remains separate (WS-2/WS-1).

### 5.6 Tracker

`useTracker.js`:
- Board loads with `/tracker?view=board` (timeout) and `/tracker/email-integration`.
- Bulk updates, Gmail OAuth start (`/tracker/email-integration/google/start` returns a redirect URL; the callback is `tracker.google.callback`), sync, and approve/dismiss detections.
- `TrackerPage` adds manual items (`/tracker/manual`) and per-item updates. ATS and JD sub-pages read `/tracker/{reviewId}`.

### 5.7 Billing (Runr Pro)

- `PricingPage.jsx` loads `/billing/plans` and `/billing/subscription`, then POSTs `/billing/checkout {plan_id, source_page}` and navigates to the returned checkout URL.
- On return it POSTs `/billing/checkout/confirm` (L137), and `/billing/portal` opens the customer portal.
- `UpgradeModal.jsx` starts checkout from a `quota_exceeded` 402.
- CREEM/webhook side: see [billing-and-creem.md](../05-subsystems/billing-and-creem.md). **WS8-G2:** outside `app.userunr.com`, `/pricing` is the marketing anchor redirect, so the in-app pricing page is not reachable there.

### 5.8 Assisted Apply connection UI

1. The extension opens `/settings/assisted-apply?request_id=<opaque>`. `parseAssistedApplyConnectionSearch` validates the id against `^[A-Za-z0-9_-]{8,200}$` (`frontend/src/lib/assistedApplyConnection.js:1,34-44`).
2. The page GETs `/assisted-apply/connection?request_id=` and normalizes the result to `pending|connected|expired|rejected|revoked|not_found|disconnected`.
3. Approve POSTs `/assisted-apply/connection-requests/{id}/approve`. The backend must return a completion URL matching `https://<32 a-p>.chromiumapp.org/runr/connect` (`normalizeBackendCompletionUrl`, L121-140); otherwise an error shows. The page then calls `window.location.replace(completionUrl)` (`AssistedApplyConnectionPage.jsx:161-162`).
4. Reject posts `/reject`. Preferences PUT only `permit_sensitive_autofill` and `permit_demographic_autofill`; `require_legal_answer_confirmation` is forced to `true` (L45-60).
5. The UI states the boundaries "never clicks the employer's final Submit button" etc. (L18-23).
6. `/apply-extension` links to the Chrome Web Store listing for extension id `najcdfohhfgbjpbokhmmekkahghfhegp`, which is also in `assistedApplyPreparation.js`.
7. The launch dialog (`AssistedApplyLaunchDialog.jsx`) prepares and launches packages. Behind `VITE_ENABLE_ASSISTED_APPLY_PREPARATION`, it creates preparations.

Extension and protocol details: [assisted-apply.md](../05-subsystems/assisted-apply.md), [apps-and-extensions.md](apps-and-extensions.md).

## 6. Invariants, failure handling and recovery

| Invariant / behaviour | Evidence |
|---|---|
| Bearer token never sent to absolute (signed object) URLs | `frontend/src/lib/api.js:500-505`; test `api.test.js:88` |
| Telemetry must never block or fail user actions; its failures are swallowed | `analytics.js:124-125`, `api.js:266-275` |
| Diagnostics never recurse on `/analytics/events` | `api.js:243-246` |
| Placeholder or empty API base falls back safely | `api.js:15-63`; tests `api.test.js:25-60` |
| Quota 402 opens the upgrade modal globally | `api.js:419-427`, `App.jsx:97-120` |
| A route render error is contained by `RouteErrorBoundary` (keyed by path) with a reload CTA | `App.jsx:59-95,218` |
| Backend session loss keeps the last good user; otherwise shows Retry | `sessionState.js`, `App.jsx:122-165` |
| `/admin*` never renders; redirects to `/` | `App.jsx:208-212` |
| Legal-answer confirmation is always required; optional autofill categories default off | `assistedApplyConnection.js:5-9,45-60` |
| Extension completion URL restricted to chromiumapp.org `/runr/connect` | `assistedApplyConnection.js:2-3,121-140` |
| Production build must embed real Jobs mode and the retired legacy nav | `frontend/scripts/production-build.test.mjs` (not in CI) |

**Known failure mode (N-1).** Each authenticated page view, session start, personalized event, and each slow or failed API call issues a POST that returns 404. The effect is silent data loss plus extra network requests. Unit tests `frontend/src/lib/analytics.test.js:28-42` and `frontend/src/lib/api.test.js:125-154` assert that these POSTs are made, which locks in the unregistered path.

## 7. Relevant tests and safe verification commands (not executed in Phase 2)

**Unit (31, `node --test`, CI job `frontend` in `.github/workflows/ci.yml:90-109`, which runs `npm --prefix frontend run test` and `run check`):**
- `frontend/src/hooks/`: `useApiResource.test.js`, `useTracker.test.js`, `useWorkspaceCvAssets.test.js`.
- `frontend/src/lib/`: `analytics`, `api`, `assistedApplyConnection`, `assistedApplyDocuments`, `assistedApplyLaunch`, `assistedApplyPreparation`, `careerAssetsRouting`, `careerEvidenceFlow`, `careerMemoryWorkspace`, `cvFeatureShowcase`, `cvStudio`, `deployVersion`, `evidenceReview`, `masterCv`, `peopleDiscovery`, `personalizedJobIntelligence`, `personalizedJobs`, `personalizedJobsApi`, `personalizedJobsCompany`, `personalizedJobsConfig`, `postOnboardingOffer`, `routeParents`, `runProgressFocus`, `sessionState`, `sourceProcessingPolling`, `supportedAssistedApplyUrl`, `trackerAssistedApply`, `trackerDescription` (each `*.test.js`).

**Build test:** `frontend/scripts/production-build.test.mjs` (`npm run test:production-build`; not CI-wired).

**E2E (4 Playwright specs, not CI-wired):**

| Spec | Targets | State |
|---|---|---|
| `frontend/e2e/career-evidence-production.spec.ts` | `/career-evidence` (mocked API) | current |
| `frontend/e2e/phase-d-jobs-cutover.spec.ts` | `/jobs/job-a` plus useful-readiness percentiles (`jobs-useful-readiness.json`: p50/p75/p95 of the first `runr-jobs:useful-render` mark over reloads, desktop and mobile projects) | current; **currently failing**: its `Workspaces`/`Runs` nav-absence assertions cannot pass because AppShell stopped honoring `retireLegacyJobsNavigation` in `4dcdda39` (pre-existing at the T54 baseline; outside the T54 allowed paths) |
| `frontend/e2e/phase-e-job-intelligence.spec.ts` | `/jobs/job-a` | current |
| `frontend/e2e/admin-operations-console.spec.ts` | `/admin`, `/admin/acquisition/*`, `/admin/job-import`, `/admin/scrapeops` (52 `/admin` refs) | **STALE**: those routes were deleted in `dd47acf9`, and `App.jsx:208` now redirects `/admin*`, so the spec would fail |

**Other:** `frontend/scripts/rc030_local_browser_check.mjs` is a manual local walkthrough that needs user and admin tokens (RC-030). Backend-side guard: `tests/test_customer_route_surface.py` (WS-10) asserts that the admin dashboard/analytics routes are unregistered.

**Safe verification commands (not executed):**
```
npm ci --prefix frontend
npm --prefix frontend run test
npm --prefix frontend run check                 # test + eslint + vite build
npm --prefix frontend run test:production-build
npx --prefix frontend playwright test e2e/career-evidence-production.spec.ts e2e/phase-d-jobs-cutover.spec.ts e2e/phase-e-job-intelligence.spec.ts
git grep -n '"/analytics/events"' 58a96674 -- frontend backend/api/routes
```

## 8. Historical decisions and supporting commits

195 commits touch `frontend/` up to `58a96674` (`git log --oneline 58a96674 -- frontend | wc -l`). Selected:

| SHA | Subject | Relevance |
|---|---|---|
| `50b8f7c4` | fix acquisition rotation incremental publishing and display feed | most recent frontend touch |
| `d44d3c0f` | production: restore canonical publication chain | |
| `dd47acf9` | Complete acquisition delivery and remove admin surfaces | removed admin router/pages, `DashboardPage.jsx`, `AcquisitionOperationsPage.jsx`, `lib/acquisitionOperations{,.test}.js`; added `/dashboard`→`/jobs` and the `/admin` redirect (merged by `550ee00a`) |
| `e728e364` | test: add RC-030 local browser walkthrough | `rc030_local_browser_check.mjs` |
| `bdd58615` | feat: add product outcome analytics and wave planning | current `analytics.js` first-party sink |
| `39d15b8f` | RC-022 separate release and runtime contracts | release metadata |
| `af94ef4c` | feat: add branded social links to CVs | `cvSocialLinks.js` (backend render dependency) |
| `f63832ab`, `e0ef7b14` | perf: compact / lightweight document library payload | |
| `6675338c`, `82368269`, `f672a08c` | editable workspace CV editor, preview-to-field jump, focus sync | `CvEditorPage.jsx` |
| `0f492a1c` | Remove redundant Matches navigation | `/matches`→`/jobs` |
| `c90eadfc`/`9c50cf79`, `7be2200d`/`cea106c1` | keep app subdomain on authenticated app; route marketing signups to app subdomain | host split |
| `1608a770`, `5c8b339f` | combine marketing sections; add public marketing and legal pages | `MarketingSite.jsx` |
| `ef78e256` | feat: connect Master CV to backend | |
| `ce2ac5e1` | Fix referrals workspace and enable people discovery | |
| `5e674e1e` | fix: migrate Creem billing to Runr Pro | billing UI |
| `42d4603d`, `027c976a` | Phase D Jobs production cutover; Phase E job intelligence | real-mode `/jobs`, e2e specs |
| `917e2588`, `63dfd30e` | bounded loading, retries, telemetry; restore valid frontend API module | `api.js` retry/diagnostics (and legacy duplicate) |
| `4f12b0e8`, `d6cf0db9` | CP-046R / CP-042R career evidence browser validation | Playwright config and spec |
| `0307b3e1`, `12f342fb`, `06a4cb17` | admin operations console / acquisition analytics dashboard | **RETIRED** (removed in `dd47acf9`) |

## 9. Current implementation status

| Capability | Classification |
|---|---|
| Router table and guards (§3.3) | VERIFIED (scope: static read of `frontend/src/App.jsx:167-311` and `frontend/src/main.jsx:50-67` at 58a96674; not rendered) |
| `/dashboard` → `/jobs` redirect | VERIFIED (scope: static, `App.jsx:229`) |
| API client base URL, auth header, retries, quota event | VERIFIED (scope: static read of `api.js`; unit tests exist, not run) |
| Frontend calls map to registered routes (§4.2, except analytics) | VERIFIED (scope: static match of literal paths against `register_routes` names in `backend/api/routes/*.py`; handler behaviour within prefix routes not traced) |
| Product telemetry `POST /analytics/events` (frontend first-party sink and API diagnostics) | PARTIAL: the client code is implemented, but the endpoint is unregistered (404, swallowed), so no delivery (N-1) |
| Firebase analytics | IMPLEMENTED-UNVERIFIED (inactive under `render.yaml`: no `VITE_FIREBASE_*`; the `firebase` package is undeclared) |
| Clerk sign-in / session bootstrap | IMPLEMENTED-UNVERIFIED (handoff records the Clerk sign-in screen reached, documentary) |
| Jobs feed on the real catalog (`/jobs`) | IMPLEMENTED-UNVERIFIED (authenticated payload not visually verified, U10) |
| Personalized onboarding page | IMPLEMENTED-UNVERIFIED; unreachable under Render real mode (`App.jsx:223`) |
| Career Evidence, Master CV, documents, CV editor/studio | IMPLEMENTED-UNVERIFIED |
| Workspaces, Quick Apply, runs, tracker, referrals | IMPLEMENTED-UNVERIFIED |
| Billing / Runr Pro checkout UI | IMPLEMENTED-UNVERIFIED; in-app `/pricing` shadowed on non-app hosts (WS8-G2) |
| Assisted Apply connection approval / preferences UI | IMPLEMENTED-UNVERIFIED (unit tests exist, not run) |
| Assisted Apply preparation (pilot) | IMPLEMENTED-UNVERIFIED, gated by `VITE_ENABLE_ASSISTED_APPLY_PREPARATION` (sync:false; value UNKNOWN) |
| CV render files consumed by API/worker images | VERIFIED (scope: static, `render.yaml:60-64,176-180`, `Dockerfile.api:56-58`, `Dockerfile.worker:55-57`, `rendering.py:1350`) |
| ReviewQueuePage, CareerUrlDiscoveryPage, DocumentAICanvasGuidePage | UNKNOWN (unrouted; retained code, no plan cited) |
| Frontend e2e (3 current specs) | IMPLEMENTED-UNVERIFIED (not CI-wired) |
| Admin operations console / acquisition analytics / DashboardPage | RETIRED/HISTORICAL (`dd47acf9`; residue: stale spec, `VITE_E2E_ADMIN`, `lib/auth.js` `isAdminUser`, RC-030 admin token) |
| Unmerged CV editor/perf/social-links work on the feature branch | UNMERGED (feature/admin-analytics-final-production @ ce3718b0), U5, labelled only |

### Deployment evidence (documentary only)

- `docs/RUNR_PRODUCTION_COMPLETION_HANDOFF.md` (records Render at `5dfdd106`, 44 commits behind baseline) says:
  - the frontend build passed and "the deployed frontend is on the final revision";
  - an unauthenticated browser check reached the Clerk sign-in at the app subdomain;
  - authenticated Jobs payloads were **not** visually verified (L78, U10).
- `render.yaml` config for `runr-frontend` is as described in §4.5. Whether that config is what is deployed is UNKNOWN. Render service details belong to [render.md](../02-deployment/render.md) (WS-7).

## 10. Confirmed gaps and unresolved questions

| ID | Gap | Refs |
|---|---|---|
| WS8-G1 | `frontend/src/lib/analytics.js:125` and `frontend/src/lib/api.js:267` POST the unregistered `/analytics/events` and get 404 with swallowed errors. This covers every page_view, session_started, about 30 personalized events and all slow/failed-request diagnostics. The unit tests assert the dead path. Owner decision needed: register the endpoint, or remove the client sink and tests. | N-1, U7, C7 |
| WS8-G2 | On hosts other than `app.userunr.com`, the top-level `/pricing` (marketing redirect to `/#pricing`) and `/` (MarketingSite) take precedence, so the in-app `PricingPage` and `HomePage` are unreachable. `UpgradeModal`'s default `upgrade_url` `/pricing` leads to the marketing anchor there. Static reading; needs a browser check. | new |
| WS8-G3 | `firebase` is imported dynamically but not declared in `frontend/package.json`; it appears only in `package-lock.json`. Build reproducibility risk. Firebase is inactive on Render (no `VITE_FIREBASE_*`), but it would receive `user_id` if configured. | new, U7 |
| WS8-G4 | Dead or unreachable code (static grep): 3 unrouted pages, 10 unimported components, 6 libs with only test importers, and the duplicate `legacyApiRequestWithRetry` (`api.js:146-200`). | new |
| WS8-G5 | Admin residue: `frontend/e2e/admin-operations-console.spec.ts` (stale, fails if run), `VITE_E2E_ADMIN` (`SessionContext.jsx:18`, `scripts/serve-production-e2e.mjs`), `lib/auth.js` `isAdminUser` (unused), RC-030 script requires `RC030_ADMIN_TOKEN`. Record in retired-features (WS-11). | C7(d) |
| WS8-G6 | `app.userunr.com` is hard-coded in the frontend and in API CORS, but `render.yaml` frontend `domains` lists only `userunr.com`. Where the app subdomain is mapped is UNKNOWN from the repo. | WS-7 |
| WS8-G7 | Frontend Playwright e2e and `test:production-build` are not run in CI. | test map |
| WS8-G8 | `docs/PERSONALIZED_JOBS_PREVIEW.md` still describes a frontend-only preview; baseline runs real mode. | new (WS-11 docs) |
| U10 | Authenticated `/jobs` payload and job cards not visually verified. | handoff L78 |
| U5 | Feature branch frontend commits `1bffdc21`, `85d4ddb2`, `77a19ba9`, `646ef39e`, `5574f396`, `06ace3ba`, `c62e2637`, `a579f499`, `0d7f2b5c` are UNMERGED (feature/admin-analytics-final-production @ ce3718b0). Same-subject commits exist on the baseline (`6675338c`, `82368269`, `f672a08c`, `e0ef7b14`, `f63832ab`, `af94ef4c`, `6ebc52d3`, `286f5708`). The residual `58a96674..ce3718b0` frontend diff mostly re-adds the retired admin files, plus edits to `analytics.js`, `api.js`, `personalizedJobsApi.js`, `JobsWorkspace.jsx`, `TrackerPage.jsx` and `ArtifactsPage.jsx`. Not analysed per commit. | U5 |
| — | Value of `VITE_ENABLE_ASSISTED_APPLY_PREPARATION` in any deployment (pilot AA-226). | UNKNOWN |

## Agent context and remaining work

**(a) Agent context packet: customer frontend**
- **Required reading:** this doc; `frontend/src/App.jsx`; `frontend/src/main.jsx`; `frontend/src/context/SessionContext.jsx`; `frontend/src/lib/api.js`; `frontend/package.json`; `render.yaml` (frontend block and the CV-render buildFilters); [backend-api.md](backend-api.md) for route names; [assisted-apply.md](../05-subsystems/assisted-apply.md) before touching `assistedApply*`.
- **Allowed paths:** `frontend/**` only. Do not edit the 5 CV-render files (`frontend/package.json`, `frontend/package-lock.json`, `frontend/scripts/render-cv-pdf.mjs`, `frontend/src/lib/cvStudio.js`, `frontend/src/lib/cvSocialLinks.js`) without coordinating a WS-4/WS-7 review, because they redeploy and change the API and worker.
- **Tests to run:** `npm --prefix frontend run test`; `npm --prefix frontend run check`; when touching Jobs, CV or evidence, also `npm --prefix frontend run test:production-build` and the 3 current Playwright specs.
- **Prohibited:**
  - reading or printing `frontend/.env.local` values;
  - restoring admin routes/pages (retired);
  - adding calls to unregistered backend endpoints;
  - sending the bearer token to absolute URLs;
  - weakening `require_legal_answer_confirmation` or the extension never-submit boundary;
  - deploys or `render.yaml` edits (WS-7).

**(b) Registry proposal**

| subsystem id | name | owned globs | primary doc | test globs | owner WS |
|---|---|---|---|---|---|
| `frontend-app` | Customer web frontend | `frontend/**` | `docs/reverse-engineering/01-architecture/frontend-app.md` | `frontend/src/**/*.test.js`, `frontend/scripts/*.test.mjs`, `frontend/e2e/*.spec.ts` | WS-8 |

**(c) Gap / ticket candidates**
1. Decide product-telemetry fate (WS8-G1, U7): either register a minimal `POST /analytics/events`, or delete the client sink, API diagnostics persistence and their tests.
2. Delete the stale `frontend/e2e/admin-operations-console.spec.ts` and the `VITE_E2E_ADMIN`/`isAdminUser` residue (WS8-G5).
3. Fix `/pricing` and `/` host shadowing, or route upgrade links to the app subdomain (WS8-G2), after a browser check.
4. Declare or remove the `firebase` dependency (WS8-G3).
5. Remove or route orphan pages, components and libs, and the legacy retry duplicate (WS8-G4).
6. Wire frontend Playwright (3 current specs) and `test:production-build` into CI (WS8-G7; WS-7).
7. Signed-in visual verification of `/jobs` (U10).
8. Owner decision on the unmerged feature-branch frontend commits (U5).

## Connections in job details (2026-10-11)

The Connections page combines manually saved and LinkedIn imported contacts.
The editor accepts a name and connection strength; existing company and role
facts are displayed from the saved contact. Each loaded Jobs detail now shows
version-bound likely public profiles, saved contacts at the employer, and
evidence-backed shared school or previous-company signals. The LinkedIn action
opens an editable, copyable connection note before opening the profile. The
email action calls the authenticated job API; an unconfigured provider and
unfound address have explicit empty states. The UI makes no comparative
response-rate claim.

## Compact Jobs tools rail (2026-10-08)

The supplied compact layout replaces the large setup cards with three small
profile, LinkedIn and Apply rows inside Quick access & tools. Saved filters share
the same right-hand column instead of consuming a separate column beside jobs.
Profile opens the existing unified completion dialog. Connection checkmarks still
use verified state; profile readiness counts the eleven existing required details,
never the sample percentage from the design reference. Mobile keeps tools above
the job list and saved filters available through their existing toggle.

## Filter interaction rules (owner instruction, 2026-10-08)

Job Function category navigation must reveal the corresponding right-hand options
on pointer hover and keyboard focus; clicking remains available for touch. This
rule applies to both quick filters and the full drawer. Filter actions must use
the existing Runr cyan button theme. Checkbox/radio choices appear one per row,
without shaded option blocks, with fixed equal-size controls. Cities suggest
prefix/text matches from the selected country's lazily loaded city dataset;
changing country clears prior cities and stale asynchronous suggestions.

## Valid suggestions and drawer saving (owner instruction, 2026-10-08)

Suggestion fields accept canonical options, not raw fragments. Arrow keys move
through matches; Enter/Add accepts the highlighted option or first valid match.
Cities use the selected country, industries/skills/functions use supported
choices, and companies use authenticated employer autocomplete. Excluded-title
keywords remain intentionally free text. No matching option means no addition.
Experience uses an Open to all switch and a single two-handle range track;
Open to all clears bounds, disables and fades the track. All Filters provides a
Confirm and save switch and filter-name input. The saved-filter plus opens that
same drawer with saving enabled. Saving submits the drawer draft through the
existing account-owned API, reports failures, and closes only after success.

### Experience slider geometry and defaults (2026-10-09)

Range inputs reset generic form padding, borders and minimum height. The rail ends
at the thumb centers; native track/thumb sizes explicitly center handles vertically.
Both experience handles initialize at zero. Open to all clears the persisted bounds
and hides disabled handles. Enabling the range starts at 0/0; moving the minimum
past the maximum advances the maximum to preserve a valid range.

### Selected experience interval (2026-10-09)

The experience rail is grey outside the selected bounds and cyan only between
handle centers. Both handles still initialize at zero. Moving the minimum right
from that initial state opens the maximum to 30 so both handles are visible;
the user can then reduce the maximum independently. Numeric bounds continue
through the existing saved-filter and feed-query contract.

### Experience handle overlap (2026-10-09)

The experience rail spans 0?10 years. Both handles start at zero. When they overlap below ten, the upper handle receives pointer input, so dragging right expands the interval while the lower bound stays put. At ten the lower handle receives input so dragging left can expand it. Moving a handle no longer jumps the other handle to the end. This supersedes the earlier 30-year rail behavior.

The experience slider uses whole-year increments only (step 1); fractional saved values are rounded for display.


## Job CV customization (2026-10-11)

The selected-job reader now mounts `components/cvCustomization/` through an AI Tools rail. The drawer assesses uploaded CV editor profiles and provides an explicit anonymized working sample, section and keyword choices, direct document editing, device-local draft recovery and HTML/browser-PDF export. The unfinished live generation pipeline is not exposed as available. Saved-profile matching and baseline assets are unchanged. See [delivery and verification](../../reports/cv-customization-2026-10-11.md).

## Hidden Jobs employer-source filter (2026-10-13)

The Jobs filter bar includes a pressed-state Hidden Jobs toggle beside Years of
Experience. It sends `employer_site_only=true`, persists in saved searches, appears
in removable filter summaries and clears with the other criteria. The backend
normalizes this boolean and filters current posting provenance (`source=employer_site`)
before counts, sorting and cursor pagination. Employer ATS postings are included;
LinkedIn-only and unknown-source records are excluded even when their apply links
point to an employer. This does not assert absence from other job boards and is
independent of the existing per-account dismissed/hidden-job list. No paywall or
schema migration is added. Focused tests cover source selection, pagination and
saved-search/query round trips.


## Jobright reference experience (2026-12-01)

The customer shell now uses ReferenceNavigation and referenceExperience.css with Jobs, Explore, Resume, Profile, Agent, Interview and Connections. Job cards normalize location/work model/pay and show explicit match coverage. Preparation keeps the selected job and owned resume revision through CV, cover-letter, question and assistant tasks. Explore interprets into editable existing filter criteria; Agent saves only after explicit review. Interview practice contains six original Runr exercises and JavaScript-only execution in an opaque sandbox iframe plus terminable worker. Coaching is excluded by owner instruction. See [implementation and release evidence](../../reports/jobright-parity-2026-12-01.md).
# CV preparation follow-up (2026-12-02)

`CvCustomization` now connects primary/explicit resume selection, parsed-CV review,
job alignment, quality diagnosis, reviewed repairs, tailoring, account versions and
PDF/DOCX export. The scoring formula is unchanged. `CvQuality` separates completeness
checks from optional in-depth AI writing review; every issue links to exact source
text. Edits invalidate the older AI report. `CvChangeReview` allows rejection of
individual wording changes, with undo restoring the prior document.

Documents uploads poll extraction before opening `CvEditorPage` for review. A
selected job is retained through that review and continuation into tailoring.
Account saves create separate candidate assets; local storage is labeled as local
recovery rather than account synchronization. The export iframe uses the same
`cvExport.js` HTML as the API PDF renderer. This module and its Node renderer are
now shared frontend/API dependencies; deployment ownership is WS-7.

See [the focused implementation report](../../reports/cv-preparation-2026-12-02.md)
for validation and limitations. No application is submitted by this flow.

## Jobs saved searches and setup rail (2026-12-02)

The Jobs rail presents single-line named searches with an active marker and an
edit pencil. Add/edit opens the shared criteria drawer; cancellation preserves
the feed, confirmation updates the existing named search, and deletion lives in
the editor. Country selection and saved-search restoration preserve multiple
countries. The top toolbar uses compact labels/counts; availability remains in
All Filters. The feed panel and filter area no longer have enclosing borders.

Account setup has three collapsed actions: resume editing (the account's primary
asset or Documents), extension installation/connection, and LinkedIn network
sync. Completion derives from account resume preference, the extension bridge,
and persisted sync status. Explore also exposes the collapsed LinkedIn URL/sync
panel. It saves only the LinkedIn URL and uses the existing extension import,
with explicit errors and the existing daily refresh limit. The Connections menu
entry is removed; `/refer` and `/referrals` redirect to `/explore#linkedin`.
Company-matched contacts remain in the job detail response and JobConnections.
See [the focused report](../../reports/jobs-sidebar-reference-2026-12-02.md).

## Profile section navigation correction (2026-12-02)

Profile section links prevent the browser's immediate fragment jump and animate
the existing page to its section beneath the sticky tabs. Hash deep links and
browser history remain supported; reduced-motion preferences use an immediate
scroll. Selecting the current hash scrolls back to that section again. The edit
pencil path now fits its 24-unit SVG canvas, including its stroke. Desktop/mobile
regression checks measure intermediate scroll positions in both directions and
the pencil bounds.

## Desktop scale correction (2026-12-02)

Removed all three `min-width:1800px` enlargement blocks from the shared CV
stylesheet. These incorrectly increased headers, controls and body text merely
because a desktop viewport was wide. The same desktop CSS sizes now apply on
1280px and 2544px viewports; drawer widths remain responsive and the mobile
breakpoint remains intact. Browser journey assertions verify the 2544px header
uses 20px text, 64px minimum height and an 80px footer rather than the previous
38px/128px/160px enlargement. REA comparisons must use identical capture
settings and report CSS viewport separately from physical screenshot resolution.

## Fixed-width drawer correction (2026-12-02)

The owner's paired 1920px screenshots exposed the missed layout difference:
Jobright's custom-resume drawer is approximately 1206px wide and right aligned;
Runr used 95vw (about 1816px). The drawer now caps at 1206 CSS pixels, with a
64px header, 18px heading, 128px comparison banner, compact 14px table text and
16px cell padding. FIX caps at 880px. Mobile still uses the available viewport.
Browser tests use the screenshot's 1920×956 content viewport and assert the
1206px drawer starts at x=714, in addition to the end-to-end preparation checks.


## Profile feedback and LinkedIn operation distinction (2026-12-03)

Profile and LinkedIn URL saves show a top-centered green success notification
only after the settings API confirms success. The portal is independent of drawer
clipping and dismisses after three seconds. Failed saves retain their draft and
show the existing error. Jobs no longer renders the catalog state banner; the
feed keeps its loading indicator and actionable failure/Retry state.

Jobright runtime evidence separates its server-side LinkedIn URL refresh from
Runr's extension-driven private network import. Runr labels the latter Import
connections/Sync connections, and URL saves never claim a network refresh.
See [the investigation](../../reports/linkedin-refresh-2026-12-03.md).

The `/tracker` route now renders compact Applied history. The old board/insights
UI is retired; existing application records and documents are retained. Cover
letters use a right drawer with rewrite, editing, exports and device-local drafts.
See [runtime evidence and verification](../../reports/letters-applied-2026-12-03.md).


## Promotion delivery (2026-12-04)

ProductGuidance hosts the campaign banner, automatic sale dialog and full-screen
pricing review. PromotionCenter coordinates existing dialogs and authenticated
campaign delivery; PromotionPricing reuses the billing catalog and checkout.
Campaigns refresh on focus and periodically, expire automatically, and keep
delivery state server-side. See [the reconstruction report](../../reports/promotions-2026-12-04.md).

Help also offers an independent promotion ribbon preview. It reuses the active campaign presentation, offsets the shell by 40px, opens pricing without delivery events, and closes without persisting a campaign dismissal. Automatic free-account delivery remains separate.
Live verification correction: keep the heading's right margin positive beside the
floated match card. A negative margin expanded the reader beyond its scrollport
and let section navigation move it sideways. Desktop/mobile browser checks now
assert that the reader has no horizontal overflow after tab navigation.

## CV score help and change review (2026-12-06)

CV help uses the browser popover top layer with viewport collision handling, matching the observed Jobright black tooltip presentation. The question glyph is symmetric within its centered SVG. Generated additions and removals participate in change review; added fields receive preview highlighting, and unchanged skills are compared by identity rather than array position. Pre-generation scoring remains absolute and cv-alignment-v1 is unchanged. See [scoring investigation and controlled trial](../../reports/cv-scoring-and-highlight-review-2026-12-06.md).

Saved CV drafts retain validated scoring requirements alongside the job/CV revision key. Restoring a draft reuses those requirements; failed analysis without a snapshot hides scoring instead of substituting heuristic requirements.
