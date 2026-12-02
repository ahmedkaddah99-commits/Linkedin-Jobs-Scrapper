# Jobs sidebar reference reconstruction — 2026-12-02

The owner requested compact Jobright-style saved searches and filters, a useful
three-action setup rail, visible LinkedIn connect/refresh on Explore, and removal
of the separate Connections navigation while retaining contacts in job details.
Extension installation review is a subsequent task, not part of this release.

REA observed the live Jobright Jobs page, edited an existing saved search without
confirming, and expanded its autofill task. The saved-search editor opens full
criteria and places Delete in the editor. Overview rows are single-line, with a
black active marker and edit icon. Saved-search editor evidence is
`ev_3f7a90bb332c98d7f7dbc451b32e98590ac2b06839849d63f54614829e0ef10f`;
expanded task evidence is
`ev_37f3a9805a50bf392fbf36006721ab5e9c8b461fe32e86f8d3e694dd02268113`;
the overview screenshot is
`ev_46be8e6acc375f091ff037bc0c9b24c7ca639fdd0d5020fc7dd486215f8e75b3`.
The reconstruction uses original Runr code and its existing APIs.

Implementation preserves named-filter IDs on edit, retains drafts on failure,
and never applies a cancelled edit to the feed. Country arrays reach the query
and saved-search payload unchanged. Compact labels keep additional selection
counts visible. Availability moves into All Filters rather than being removed.

The resume task opens the owned primary document editor, or Documents for first
upload/selection. Extension completion requires a successful bridge response.
LinkedIn URL changes patch settings; network refresh invokes the existing
extension message and reloads authenticated sync status. The extension requires
installation, an approved Runr connection, and a signed-in LinkedIn tab. Errors
and free-plan cooldown remain visible. URL entry alone is not a completed sync.
No real account data is copied from Jobright or silently imported during review.

Validation: 212 frontend unit tests, ten desktop/mobile browser checks, two
backend LinkedIn sync tests and ESLint pass. Browser checks mock the API and
extension boundary; they do not prove the installed extension's live scraping.
The release smoke separately verifies multi-country named-filter lifecycle,
synthetic network import, authenticated status readback and job-specific contact
projection in a disposable account. Provider calls and email sends are excluded.

Final release `1773e070af8bdb8ccdb2c17c39e13b0e83a02013` is live and verified.
Staging and production smoke pass, including named-filter create/activate/edit/
delete, sync status readback and matching-job contact projection. Two additional
desktop/mobile checks pass after keeping Explore's prompt steady when the panel
expands. A small Jobs header height correction prevents sort-control clipping.

Live UI verification observed 30 stored LinkedIn connections and a saved sync
timestamp. The browser did not expose a connected Runr extension, so a fresh
real-account network scrape was not performed. Resume preference returned no
primary asset; its task correctly offers Documents rather than claiming done.
One initial Clerk request reset recovered on reload; final authenticated status
requests returned HTTP 200. The visual review made no account changes.

Private paired screenshots, `review.html`, release/smoke receipts and test logs
are in `main-pages-reconstruction-2026-12-02` beside the original capability
mapping. `rea-evidence.json` retains 17 evidence records; final Runr screenshot:
`ev_0698527c2b61f37a460f00fb3f64a0332fb6008f35f93d4aeea3201195297277`.
