# Jobright reference implementation — 2026-12-01

Runr adopts the observed Jobright navigation, job-card hierarchy and contextual preparation flow while retaining Runr branding, account data, source qualification and existing application services. The owner authorized implementation, commit, sync and deployment on December 1, then excluded coaching because no providers are available. No coaching route, catalog or sidebar entry ships.

The original evidence remains in the adjacent `runr-jobright-capability-mapping-2026-12-01` directory: `report.html`, `detail-findings.json`, `capabilities.json`, `journeys.json`, `implementation-guide.json`, screenshots and REA captures. Browser interaction uses REA. Browser tests below use deterministic API fixtures; their screenshots are implementation QA, not evidence that production AI or email providers were invoked.

## Delivered behavior

- Consistent sidebar and header, Recommended/Liked/Applied/External views, functioning navigation and no inert help/notification controls.
- Compact job cards: cleaned locations/work models, source-supported compensation, recency, company context when present, qualified availability, visible partial coverage, save and preparation actions. Original source locations remain expandable. Title cleanup removes only a corroborated employer suffix and retains the source title in the view model.
- Match dimensions retain transparent uncertainty and direct editable profile gaps to the relevant section. Employer-data gaps are not presented as candidate failings.
- Selected job → owned resume → tailor CV / cover letter / application question / assistant → edit and review → export. Revision conflicts, ownership, paid boundaries and concurrency checks remain enforced. No application is submitted.
- Resume library with a clear upload action, contextual advanced tools, real status/target role, generated artifacts and one persisted account primary resume. Preparation prefers that resume unless a job draft already selected another.
- Conversational Explore with examples, whitelisted taxonomy, visible unsupported constraints, editable review and manual filters. Agent setup saves a search only after confirmation and makes no automatic applications.
- Persistent outgoing-alert preferences, saved-search scope, daily/weekly digest, capped instant checks, TLS SMTP adapter, signed unsubscribe, delivery deduplication and verified private backup. Incoming application-inbox sync remains a separate feature.
- Original interview practice with six questions, explanations, hints, solutions, URL question state, device-local progress, company target and JavaScript coding workspace. Code runs in an opaque sandbox iframe and terminable worker with outbound connections blocked by CSP.

## Finding coverage

| Audit findings | Implementation / disposition |
|---|---|
| F001–F003 | Normalized location, work-model labels and supported salary on cards. |
| F004–F007 | Partial assessment coverage, discoverable dimensions, preparation action, freshness chip. |
| F008–F012 | Removed inert actions; upload, tailored letter, designs and question-response destinations match task intent. |
| F013 | Existing advanced filters retained; not duplicated as a new subsystem. |
| F014 | Alert workflow implemented; actual delivery depends on the owner's existing SMTP configuration. |
| F015 | Decorative icons in changed controls are hidden from assistive technology; the entire legacy UI was not audited. |
| F016–F017 | Available company context and truthful source qualification retained. |
| F018 | New dialogs have explicit close/Escape and restore focus; no forced tour. |
| F019 | Corroborated employer boilerplate cleanup only; no speculative role rewriting. |
| F020–F024 | Resume entry point, contextual specialist tools, separated email settings, concise billing recovery and transparent uncertainty. |
| F025 | Original question bank and company target shipped. Jobright's employer-reported paid dataset was not captured or reproduced. |
| F026–F028 | Working JavaScript practice, explanations, filters and deep-linked question state. No unsupported programming-language choices. |
| F029–F033 | Primary/status/target context, simplified main task, stable navigation labels, actionable missing data and smaller match treatment. |
| F034 | AI preparation and interpretation explain Pro boundaries. Original practice is available without a fabricated paid content catalog. Existing checkout remains unchanged. |
| F035 | Desktop geometry and mobile overflow assertions, with visual screenshot review. |
| F036 | Conversational search examples, constraints, review and manual alternative. |
| F037 | Coaching excluded by owner instruction; no imaginary coaches or booking links. |

This is functional reference parity for the implemented journeys, not a claim that Runr owns Jobright's proprietary matching formula, question database, human services or private backend. Real AI output remains subject to provider availability and review. SMTP credentials and a verified sender must be configured before email delivery can be verified; selecting SMTP alone does not provide those details.

## Verification

- Python 3.12.7 project venv; 38 focused backend tests passed, including ownership, revision conflicts, paid boundaries, grounding, alerts, backup readback and collections.
- 206 frontend unit tests, ESLint and Vite build passed; 26 desktop/mobile Playwright checks passed. The suites cover the changed journeys and existing CV editing/export. Final counts and deployed revision are recorded in the release receipt.
- Coding tests execute a correct solution, interrupt an infinite loop and reject outbound fetch. Isolation follows [MDN worker CSP guidance](https://developer.mozilla.org/en-US/docs/Web/API/Web_Workers_API/Using_web_workers) and [CSP sandbox behavior](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy/sandbox).
- Screenshots are generated under `frontend/test-results/`. Reference captures remain alongside the original mapping rather than adding authenticated account screenshots to Git.

## Release and rollback

`deploy/package-jobright-parity.mjs` builds from a committed isolated checkout using the existing public Clerk configuration and explicit production flags. It hashes every packaged file and checks the active backend dependencies against the reviewed baseline. Test authentication must be absent.

`deploy/deploy-jobright-parity.py` runs with the VPS Python 3.12.7 venv. It locks deployment, verifies the archive and live baseline, clones the active API runtime with hardlinks, then replaces changed files atomically so existing overlays remain intact. A temporary loopback API passes authenticated smoke checks before switching the candidate service. Only then does nginx change to the new frontend. Workers, acquisition and the main schema remain unchanged. The alerts service inherits the active API environment stack, uses a separate persistent database and performs verified private backups. SMTP delivery remains disabled until configured.

The installer stores the original nginx configuration and private systemd/environment rollback material under `/srv/runr/ops/jobright-parity-<commit-prefix>/`. Any installation failure restores those files and readiness-checks the previous API. The release manifest distinguishes the preserved backend base from the overlay commit; frontend release metadata contains the exact built commit. The original shared dirty checkout remains untouched; sync uses the isolated feature branch.

SMTP settings: `RUNR_ALERT_SMTP_HOST`, `RUNR_ALERT_SMTP_PORT` (587 STARTTLS or 465 TLS), `RUNR_ALERT_FROM`, optional `RUNR_ALERT_SMTP_USER` / `RUNR_ALERT_SMTP_PASSWORD`. The deployment provisions a private unsubscribe secret. Store credentials in a private environment file included by both API and alerts service; never put them in Git.


## Verified production receipt

Deployed code: `a6dc90439aecb90f289386a006526ef7527cfa9e` on `feature/jobright-parity-20261201`. The frontend public release matches that commit; the API serves the verified overlay on the preserved prior runtime. Public authenticated checks and alert backup readback passed. The alert timer is active and records `sender_not_configured` with verified backup; no emails were sent. Coaching is excluded.

Final validation: 206 frontend unit tests, 38 backend tests, 26 desktop/mobile browser checks and the production-build assertion. REA observed the signed-in live pages, including corrected DOCX labels and compact employer location. The adjacent mapping directory now contains `release-review.html`, 18 live/before screenshots, 18 retained QA screenshots and `evidence/rea-release-verification.json`. The original Runr job URL was restored. Screenshots remain local because they include authenticated account data.

Machine-readable receipt: [jobright-parity-2026-12-01-release.json](jobright-parity-2026-12-01-release.json). Later documentation commits do not change the deployed code revision.
