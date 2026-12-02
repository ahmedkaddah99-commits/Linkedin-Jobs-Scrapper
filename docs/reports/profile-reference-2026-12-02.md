# Profile reconstruction from the live reference

The owner requested Jobright profile appearance and interaction parity using REA
against the two authenticated pages at CDP `127.0.0.1:9333`. Implementation is
isolated on `feature/profile-jobright-20261202`, based on verified live commit
`2d208226ef2939c573df4bd69a88ef9bfc6b99de`. The shared acquisition checkout is untouched.

## Observed reference

REA established the two target identities, captured the Jobright DOM and
accessibility tree, and opened each of its five edit drawers without saving any
reference-account changes. The screenshot timeout was caused by a minimized
browser window; restoring that window allowed REA screenshot capture.

| Observation | REA source Evidence |
|---|---|
| Target identity | `ev_8a89d983c8dc9e742cd2a8bb67bf53017e05c1349ec9e7e9bdd75c24c92a80b2` |
| Five sections, sidebar, content | `ev_eed309be9d8c82ca5ae6165392a4a86bda3ff69eb1535fd4830d4b6c44ecc9e6` |
| Visible reference pixels | `ev_5709bf10712687ef108ba145ed73d101d16b44ac1907a4fa2ae32eec81093d0c` |
| Personal drawer | `ev_619b9ac775062b916172b9c0cd0355a602b42fd9545ac32fba8686510ae8a759` |
| Education drawer | `ev_5a0a325dcf3333f81b38ed5ffe88232d5d701a114b85b7c4f63a1c4c309ac12a` |
| Work drawer | `ev_8b7f5babb5f91781e92a5cd90cb745d244d2fc40d98b8e906887effe910f1ae9` |
| Skills drawer | `ev_6fde13cdc98d52bca566b1c1dab661b83413fd1df7a1b6a81fa3481e0624a3f4` |
| Equal Employment drawer | `ev_df8d3e35eeff6dd294502272cd8b2700b502c23c70f4c85bc0dc687b421ef4ce` |

Supplemental Playwright measurements record computed styles, settled screenshots,
form inputs and dropdown options. The private evidence directory is adjacent to
the repository at `runr-jobright-capability-mapping-2026-12-01/profile-reconstruction-2026-12-02`.
The initial failed click used an image selector while the reference used an SVG;
the corrected SVG selector completed. Attach-window omissions are preserved in
the REA evidence; no claim is made about prior network activity.

## Resulting behavior

- Five sticky anchors, privacy line, 16px card corners, identity pills, green
  timeline, neutral skill tags, question/answer rows and 348px actions panel.
- 808px drawer with 64px header, Update action, sync notice and light form fields.
- Split names, email, phone type/code, structured address, LinkedIn, GitHub and portfolio.
- Education/work records can be added, removed, reordered by drag or keyboard,
  and edited with month ranges, current flags, summary and separate bullet text.
- Country flags select the employment countries. Citizenship exposes dependent
  authorization questions; optional demographic answers use observed choices.
- Skill tags support Enter, blur, removal and duplicate prevention while retaining
  commas inside a skill. Section saves preserve unrelated facts and preferences.
- The extension profile package consumes the saved address, education, work and
  skill records. Explicit clears do not resurrect an older CV's skills.

No Jobright code, account data or proprietary assets are shipped. Inter comes from
Google Fonts under its bundled OFL; flag images are public national flags obtained
from FlagCDN. Reference account content stays in private screenshots and evidence.

## Verification and limits

The frontend unit suite, ESLint and Vite build pass. Sixteen desktop/mobile
browser checks cover all sections, persistent edits, add/remove/order, custom
record values, date validation, current flags, sensitive-answer selections,
save-failure retry, skill clears, drawer width, focus/Escape, anchors and the
extension install requirement. Two of these exercise the real Python matching rubric after saved skill edits. Twenty-three backend tests cover normalization/readback,
whitelisting, partial saves, clears and extension data projection.

Browser persistence tests mock the HTTP boundary; they do not prove live database
writes or a real extension network sync. The release installer separately stages
the exact package and exercises authenticated settings save/readback/clears with
a temporary account, plus the existing ownership/CV rendering checks. It removes
the temporary account and assets afterward and rolls back on activation failure.

School/major/title suggestions use saved Runr records and allow custom text.
Company search uses Runr's catalog. These suggestion datasets are not identical
to Jobright's. LinkedIn Refresh invokes Runr's extension network sync, rather than
Jobright's public-profile enrichment. Runr identity, paid-plan behavior and
extension permissions remain authoritative. Global pixel identity and identical
proprietary backend behavior are therefore not asserted.

## Release

`deploy/package-profile-reference.mjs` verifies the active receipt and exact live
baseline, packages only three backend files plus the full production frontend,
and hashes its contents. `deploy/deploy-jobright-parity.py` preserves the active
runtime overlay, stages API port 18002, runs the authenticated smoke, then changes
the API/frontend together with rollback. No migration or acquisition/worker change.
Private deployment receipts and paired screenshots accompany the evidence directory.

The first live release was `fcd145f23c8b7b2cb47533b19872866ae85d77e3`.
Its staging and production smoke passed, including settings persistence/clears and
real PDF/DOCX rendering. Settled live comparison then exposed an 816px employment
drawer (the other drawers are 808px), the three-column education Major/Degree/GPA
row, and different scrollbar geometry. These measurements guide the follow-up
polish. Legacy combined degree strings are split for editing and recombined into
canonical CV text on save; education detail bullets remain saved but are omitted
from the reference overview.

Final implementation release `5bcad6127416d1bbf8175d16313cbb0eb3e844bc` is live
and verified. Staging and production smoke both passed, including authenticated
profile save/readback/clears, ownership boundaries and real PDF/DOCX export.
Validation totals: 212 frontend unit tests, 23 backend tests and 16 browser checks;
ESLint and the production build passed. The final live review opened and closed
all five editors without changing either account's data. At the observed
1866×964 viewport, both applications use 808px personal/education/work/skills
drawers and an 816px employment drawer. Small font-metric differences remain;
the heading widths measured 98.59px and 99.20px respectively.

Private `profile-reconstruction-2026-12-02/review.html` contains paired live
overview and editor screenshots. That directory also retains final release,
staging/production smoke and measured UI receipts. Final REA page evidence is
`ev_ab9329d8e9cb6b77614fc5219369a376669f08789c8ec7436d56b190d0d48ff0`;
the screenshot is
`ev_18397ce074272f76fdb45fe1ea2db2dabdbf283316a07a728900028f93d351c6`.

Follow-up release `aa71308b0d173cb75592a7380146e0dfbbb2f2c2` fixes instant
section jumps and the clipped pencil tip. Four focused desktop/mobile navigation
checks pass, along with ESLint and the production build assertion. Live scrolling
recorded 21/32/36/12 intermediate positions for Work Experience, Skills, Education
and Personal. Pencil bounds including stroke are inside its 24-unit canvas.
Staging and production smoke passed. Private navigation receipts/screenshots and
`rea-navigation-fix-evidence.json` retain the evidence; final screenshot:
`ev_762c0cff3f8bc8d7634693163e691906b70af26e719f939b744aeddf6de7491e`.
