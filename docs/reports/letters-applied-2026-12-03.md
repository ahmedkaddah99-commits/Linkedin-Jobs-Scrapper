# Cover letters and Applied history — 2026-12-03

## Runtime observations

Used the existing Jobright and Runr Edge tabs at CDP `http://127.0.0.1:9334`.
REA established target/page evidence; Playwright over that endpoint exercised
the existing session. Evidence is retained outside Git in the adjacent mapping
directory `letters-applied-2026-12-03`.

Jobright's job-detail AI Tools has Build Cover Letter, changing to View Cover
Letter after generation. Build starts generation immediately from the account's
resume. The right drawer is 1,176px wide at a 1,600px viewport, with paper preview
on the left and AI Rewrite / Editor on the right. Loading estimates 10–20 seconds.
One available daily credit became zero after generation. The completed letter
offers three suggestions (tone, opening paragraph, job tailoring), a free-text
request, microphone, Edit, copy, Download and Apply. Download opens PDF and Word
choices. PDF download succeeded; Word's menu entry was observed. Existing letters
reopen with last-updated information and Regenerate. Editor uses rich text;
the generated document includes a contact header and bold achievements.

Applied opens a full page with search, Export, Manage list and a compact table:
job/company/logo/location/work model/salary, applied date, status and resume.
Observed one genuine application, then two rows after temporarily confirming
another role. Choices: Applied, Interviewing, Offer Received, Rejected, Archive.
Manage replaces search/actions with instructions, selection count, bulk status,
Delete and Done; adds select-all and row checkboxes; disables individual statuses.
Zero selections disables bulk actions. Deleting the temporary comparison record
restored the original one-row history. The genuine record and original employer
tab were preserved. No employer application was submitted.

Apply first displayed a resume-customization promotion with Apply without
Customizing. Continuing opened the employer tab and Did you apply? with Yes,
No and close. A tracking record appeared after Yes completed; navigating
immediately after the click can cancel the request.

Unverified: Jobright's backend prompt/model, Rewrite/Regenerate inference after
exhausting the reference credit, microphone behavior, Word download bytes and
the Export file format. Several screenshots timed out; the multiple-row layout
was verified in the live accessible DOM. Existing letter screenshots and PDF
remain outside Git. Explore Beta still relies on the earlier first-visit screenshot.

## Implementation

- Replaced the old `TrackerPage` board, insights and drawers with Applied history
  at `/tracker`. Existing application records remain. Search, date sorting,
  status filtering, individual/bulk updates, selection, confirmation and removal
  use the account-owned API. CSV exports filtered actual rows, escaping formulas.
  Source logos/metadata appear when available. Missing resumes remain blank.
- Catalog jobs marked applied project into history with stable account-bound IDs
  and `/jobs/:id` links. Status changes persist into the existing record store.
  Applied removal sets a tombstone; it preserves catalog jobs and documents.
  The legacy destructive bulk endpoint retains its existing restrictions.
- Cover letters use a right drawer, immediate generation from a primary/only
  owned resume, preview, rewrite suggestions/custom instructions, editing, copy,
  PDF/Word downloads, saved reopening, Regenerate and employer Apply. Source
  selection is required when no default exists. Existing preparation drafts
  migrate on read. Drafts remain device-local and account/job scoped. The AI
  tool changes to View cover letter after saving.
- Runr's Sprint, ownership and revision boundaries remain. Rewrite receives the
  reviewed text and requires resume evidence; unsupported figures in instructions
  are rejected. Exports use the reviewed text without AI regeneration. PDF shares
  escaped preview HTML; Word uses the same text. No fictional daily credits.
  Runr's editor is plain text; reference rich formatting and voice input are
  not reproduced.
- Employer Apply opens its destination, then offers Did you apply? Only Yes
  records an application. Checklist numbers have fixed centered circle geometry.

## Verification

214 frontend unit tests, ESLint and Vite passed. 52 focused backend checks passed,
including HTTP ownership, catalog projection, status readback and history removal
while preserving records. Desktop/mobile browser journeys cover two-row history,
filtering, export, bulk updates/removal, letter generation/rewrite/edit/download,
saved reopening/migration, explicit Apply confirmation and checklist centering.
An initial geometry check ran before lazy-route mounting; waiting for the
checklist resolved the test race. Browser AI/export responses are fixtures.
Release smoke additionally checks actual PDF/DOCX rendering and temporary-account
API persistence before and after cutover. Live receipt follows after activation.

## First live verification

`af037af0b07104106be5f8ae41cdfa91db7f4ff2` deployed and passed both staging
and public authenticated smoke checks. The existing Edge session displayed five
real applications, no old tracker heading, and three 16px checklist circles with
zero horizontal/vertical text-center error. Laptop sidebar compacting, header
search/upgrade and removal of the extra job-count row were confirmed.

Real cover-letter generation from an existing owned baseline CV returned HTTP
200 in 7.9 seconds. A subsequent opening-paragraph rewrite returned incomplete
provider JSON without required evidence. The original letter remained intact.
The follow-up requires complete-letter text and evidence even for rewrites, and
retries incomplete JSON once under the same grounding checks. Invalid evidence
and unsupported claims still fail; no fabricated evidence is substituted. A
regression covers one repair attempt and the hard two-attempt bound. Provider
errors no longer display an unrelated upgrade link. Final receipt follows.

The deployed correction (`c8dcfb41dc0e5c8b2d9ee16a282a0348dd67a05c`) passed
staging and public smoke again. A real rewrite then returned HTTP 200, a complete
2,970-character letter and eight supporting quotes. Actual UI PDF and Word
downloads succeeded; Word text exactly matched the reviewed text. A separate
desktop/mobile regression verifies rewrite controls remain disabled until a
saved letter's owned resume revision has loaded, preventing an early no-op click.

## Final deployed result

Implementation `144093241f6a68f64d8bd6ddcb9b97e1e542640f` is live for both
frontend and API. [Release receipt](letters-applied-2026-12-03-release.json).
Staging and public authenticated checks passed again. The existing user session
shows five preserved applications, no old tracker heading, compact navigation,
cleaned locations, and zero center error on all three setup badges. The Jobs
filter controls occupy two rows at 1,272×596; search and upgrade are in the header
and no separate matching-job count is rendered. The Edge tab is left on Applied.

Verification totals: 214 frontend unit tests, 53 focused backend checks across
the initial and follow-up runs, 10 distinct desktop/mobile browser journeys,
ESLint, production build assertions, real generation/rewrite, exact Word-text
readback, and actual PDF/Word downloads. No employer form was submitted. Temporary
release-probe accounts and files were cleaned up. Reference limitations and the
plain-text/voice parity gaps above remain explicit; exact hidden model/prompt
equivalence is not claimed. `detail-findings.json` in the adjacent mapping folder
was updated with the observed and implemented behavior.
