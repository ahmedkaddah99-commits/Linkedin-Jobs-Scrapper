# CV scoring and change review — 6 December 2026

## Outcome

Score help now uses a centered SVG question mark and a viewport-constrained, black 250px tooltip in the browser top layer. Hover, focus and click expose it; pointer exit, blur, outside click and Escape dismiss it. Escape dismisses help before closing the resume. Placement flips above near the bottom and stays within the screen. Native popovers require a modern browser, including the tested Edge 158 session.

Generated additions, including new skills, now receive change highlighting. Unchanged skills keep their identity when reordered. Individual change review includes additions and removals, and rejection removes an addition or restores deleted content rather than leaving undefined array entries.

Saved tailoring now persists the analyzed requirement snapshot with the draft, keyed by account, job content/version, CV and revision. Reopening reuses that snapshot, keeping its score basis stable. A failed analysis without a snapshot shows Assessment unavailable instead of a fallback score. Older drafts may require analysis once.

Runr's pre-evaluation remains absolute. The scoring implementation and backend generation were not changed. Jobright's private score formula cannot be established from its frontend or these two controlled trials; substituting an invented relative formula would misrepresent the evidence.

## Controlled live trial

REA inspected the existing Jobright/Runr Edge tabs at CDP 9334. The same 187,298-byte AhmedKaddahCV-P-NW.pdf was selected explicitly: Jobright resume 3764187350437722931; Runr asset asset_4ecd7142d4574219, revision 0. SHA256: bda1f7b23a22d49fe7725879130f3a5f109abb3886c2cf80f7e85d2c83a80308. Neither default/primary CV was changed.

The same Simon-Kucher Consultant – Americas and Guidehouse State and Local Government Consultant postings from the 5 December trial were reused, including Runr's existing manual imports of their employer text. All offered missing keywords, all four sections, Full Edit and no follow-up rewrite prompts were selected. Exactly two Jobright tailoring credits were consumed, 2 → 1 → 0. No application was submitted.

| Job | Jobright | Runr | Jobright preview | Runr export |
|---|---|---|---|---|
| Simon-Kucher | 3.5 → 8.0 | 3.3 → 6.0 | 2 pages, 930 words | 3 pages, 827 words |
| Guidehouse | 4.5 → 9.0 | 3.1 → 5.7 | 2 pages, 944 words | 3 pages, 831 words |

Counts use PyMuPDF text split on whitespace. Jobright PDFs are the actual highlighted preview blobs, preserved for the audit. Runr PDFs are actual UI downloads.

Identical uploaded bytes do not imply identical parsed content: flattened non-metadata string fields contain 860 words/7,148 characters in Jobright and 890 words/7,191 characters in Runr. These are structured-field counts, not PDF counts. Runr retains the headline, folds internship/work-schedule labels into company/date fields, splits the parenthesized GenAI tools skill at commas and places a project URL in a bullet. Jobright stores dates and labels separately, preserves that skill as one string and retains project organization/location fields differently. Both now retain the thesis.

## Scoring evidence and limits

Jobright's tooltip describes presentation of the candidate's qualifications against the specific job. Its overview endpoint returns pre-generation score and dimension severities; the diff endpoint separately returns the generated score. In both old and new trials its scores rise by 4.5. This establishes the observed behavior, not a normalization formula. Exact weights, model, prompt, attainable ceiling and whether the score represents relative improvement remain unknown. There is no client-side scoring equation to reproduce.

Runr uses cv-alignment-v1: title 20%, dated experience 20%, industry 15%, distinct ATS keywords 30%, summary priorities 15%; unavailable dimensions are excluded and weights renormalized. Phrase/alias matching differs from semantic assessment. Each before/after pair uses the same extracted requirements. New prose does not improve the title or summary dimensions in these cases. Skill additions increase keyword and industry term coverage. Keeping all original prose and adding only the generated skills yields 6.2 and 5.9, higher than the actual 6.0 and 5.7, because shortening removes a formerly matched keyword.

Matching Jobright's numbers reliably would require its semantic requirement taxonomy and scoring rubric, or independent calibration against a much larger labeled set. These two examples cannot identify a private algorithm. No numeric boost or profile-relative normalization was introduced.

## Highlight audit

Jobright changed the summary, 6/7 experience bullets, 4 project bullets per job, and added 6/7 skills. Its returned change flags agree with the baseline and generated strings; the actual PDF contains corresponding green paint. Highlights mark whole changed paragraphs/skills, so unchanged words within a changed paragraph are also green. That is field-level highlighting, not a word-level diff.

Runr changed summary punctuation, shortened 13 experience bullets per job, left projects unchanged, and added 12 skills per job. Before the fix each rendered document had 12 missed highlights and zero falsely highlighted unchanged fields. Added skills were also omitted from the individual-change list. Focused UI checks cover the corrected behavior; production field-by-field acceptance is recorded with the release evidence.

## Verification

13 existing scoring/normalization unit tests pass; lint passes for affected components; ten focused desktop/mobile browser cases pass, including tooltip hit testing/centering, additions/rejection and the customize-edit-export-restore journey. An expanded run passed eight desktop cases but the old upload continuation test timed out because it assumes Upload opens the file chooser directly; the shipped upload flow now opens its upload dialog first. That unrelated test was not weakened.

Evidence lives in the adjacent mapping directory, actual-cv-comparison-2026-12-06: raw baseline/overview/diff/generation responses, request ledger, source and rendered HTML, PDFs, screenshots, reproducible audits and the standalone comparison report. Deployment and live acceptance are recorded there after frontend activation.
