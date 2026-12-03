# Jobright navigation and Runner guidance — December 3, 2026

## Owner follow-up: compact laptop navigation and filter count placement

The sidebar now collapses automatically to a 72px icon rail on desktop below
1600px wide or at most 760px high. Its expand/compact control preserves a manual
choice until the responsive breakpoint changes. Full accessible names and hover
titles remain on route and utility controls. Mobile retains its full drawer.

The separate matching-job count and sort row above the feed is removed. Sorting
sits on the filter action row; toolbar padding is 10px vertically. Narrow desktop
uses all eight quick selectors above the action row and a 280px account rail,
recovering space for labels and job cards. Job counts appear in the selection
popover or All Filters dialog before Confirm. They use the actual unconfirmed
draft through the existing feed query with `limit=1`; the response total is used,
not the number of returned cards. Requests debounce 350ms and cancel on edits or
closure. No draft is applied until Confirm, and unavailable counts stay explicit.

Local verification: 212 unit tests, ESLint and build passed. Twenty existing/
responsive browser checks passed, with two desktop-only cases skipped in the
mobile project. The two count-preview cases passed in a focused rerun after
correcting their mock to use the API's `posted_within_days` parameter. They verify
the draft count changes from 42 to 17, results remain unchanged until Confirm,
and the count disappears when selection closes. Laptop screenshots were visually
reviewed with the compact rail, inline sorting and no feed-count row.

Deployed and pushed code: `c89ec26c7c5abc243c4d7d87b739e2970a7eec8b`, served
from `/srv/runr/releases/compact-layout-c89ec26c/frontend/dist`; the public release
endpoint confirms the SHA. Package SHA-256:
`a8e22c83cfb1837b03f27414c3d7563374840bf538d9afd73d7c039e71f54dd4`.
Live 1366×768 verification measures sidebar width reduced from 240px to 72px,
toolbar height from 104px to 92px, and first card top from 212px to 156px (56px
recovered vertically). Manual expansion works. Automatic rail behavior and two
filter rows were checked at 1280×800, 1440×900, 1920×1080 and 1920×720 after the
existing layout transition settles. No persistent horizontal overflow occurred.

The real filter preview returned 64 jobs, then 6 for an unconfirmed Past 24 hours
draft (HTTP 200). Escape preserved the original Date Posted selection and feed;
no applied-feed request was made for that draft. All Filters then showed the
original 64 count. Mobile retains a 240px drawer, and its filter dialog fits the
viewport with a visible count. No page errors were recorded. The browser remains
on the user's original Jobs route with viewport overrides cleared. Evidence:
`compact-layout-deployment-verification.json` and `live-compact-*.png` in the
sibling evidence directory.

## Owner follow-up: reference artwork and two-row filters

The owner requested the same reference imagery temporarily, to be replaced with
Runr artwork before launch. The original observed Autofill PNG, Hidden Jobs JPG,
Messages empty-state SVG, header lightning SVG and Explore promotion image/effect
assets are bundled locally in `frontend/public/images/reference-guidance`.
`sources.json` records upstream URLs and SHA-256 hashes. Four matching symbols
were extracted from the reference icon sprite for the introduction. The symbol
choices match the supplied screenshot; a fresh announcement could not be opened
in the current reference session. `GuidanceArtwork` centralizes the asset path
and Sprint composition so replacement does not require changing destinations.

The reference Autofill modal measures 480px wide with a 432×344 image and 24px
horizontal content padding; Runner now uses those image dimensions and placement.
Hidden Jobs uses the 432×216 preview. Original preview imagery remains clearly
illustrative, while Runr's existing free-filter behavior and application review
requirements remain intact. Messages uses the reference 88×88 empty illustration.
No live job inventory, product entitlements or reference-brand copy is inferred
from these temporary images. Exact animation timing was not recovered.

The three-row filter problem came from wrapping eight quick filters above an
independent action row. The desktop layout now reserves two rows: at narrower
desktop widths the final two filters share the second row with the actions; at
wide desktop widths all eight filters sit above the action row. Long labels can
truncate, retaining full accessible names and tooltips. Mobile still wraps.
Browser checks measure rows at 1280, 1440, 1600 and 1920px and open the final
Years of Experience filter at each width, alongside checks for loaded local
artwork and the existing guidance interactions.

Follow-up verification: 19 guidance browser tests passed; the desktop-only row
test is intentionally skipped in the mobile project. The row test passes at all
four desktop widths. Desktop screenshots of the announcement, Autofill promotion
and two-row filters were visually reviewed. The initial row-test attempt ran
before React mounted its controls; adding an explicit eight-filter wait resolved
that test race. No application behavior was changed to satisfy that race.

Deployed follow-up code: `28e056dfe89e77f641572df3c10da2577a26fa4a`, pushed
to the implementation branch and served from
`/srv/runr/releases/guidance-art-28e056df/frontend/dist`. The public release
endpoint confirms that SHA and the source branch. Final unit/lint/build checks
passed (212 unit tests). The deployed package SHA-256 is
`b92e8a3a8ef8603a3d1d78e43b4ef936dce05503bccee22eaac0b2fa6539d0e8`.

Live signed-in Runner verification confirmed exactly two filter rows, with top
coordinates 80px and 120px, at all four desktop widths and no horizontal page
overflow. All 13 artwork assets return HTTP 200 and match the recorded content
hashes after normalizing SVG line endings; PNG/JPG bytes match exactly. Autofill
renders at 432×344 on desktop. Introduction icons, Hidden Jobs preview and
Messages illustration load; Escape/close dismissal works. At 390px mobile the
Autofill dialog and image fit without internal horizontal overflow and close
normally. No browser page errors were recorded. The paid live account does not
exercise the free-plan Explore promotion; that path remains covered locally.
Runner was restored to Explore, and viewport overrides were cleared in both
existing tabs. Receipt: `artwork-deployment-verification.json` in the sibling
evidence directory, with `live-two-row-filters-*.png` and `live-reference-*.png`.

Implementation checkout: `runr-profile-jobright-20261202`, branch
`feature/profile-jobright-20261202`. The older shared acquisition checkout was
left untouched. The frontend implementation was committed, pushed and deployed
on December 3, 2026 as `6cc7108b88cc5050756f630dfc471958e7d6981c`.

## Evidence and scope

REA MCP connected to Edge at `http://127.0.0.1:9334` and selected the existing
Jobright and Runner tabs. REA inspected Runner's live Explore page and performed
controlled Jobright scenarios. The retained bundle is in the sibling evidence
directory `runr-jobright-capability-mapping-2026-12-01/navigation-flows-2026-12-03/rea-evidence.json`.
It contains 44 records, including intermediate accessibility captures. No account
credentials are copied into this report. Raw captures contain account page text
and are kept outside the repository.

The attached screenshot is evidence of the announcement's appearance over Jobs:
centered white dialog, dimmed backdrop, four benefit tiles, an upper-right close
control and a full-width trial action. It does not prove the triggering handler,
repeat policy, Escape/backdrop behavior or button destination.

The same announcement was already open when REA first inspected the live tab
(`ev_d055b0b49e9519af51c98f1d0b0667ff555c915496b5073af318cc8fd73f8c90`).
Reloaded Jobs scenarios also captured it before its CTA was used. The CTA then
reached `/agent`; subsequent Jobs visits did not reproduce the announcement.
This is session evidence, not proof of a server-side or permanent first-visit
rule. The original Explore click happened before this investigation, as reported
by the owner; its causal relationship to the announcement remains unverified.

REA later hit a fixed service-worker preflight timeout and retained browser
cleanup ownership. Its close/status recovery did not make a later scenario
usable. Additional Resume and Interview inspection used an independent
Playwright CDP connection to the same Edge instance; those observations are
explicitly labelled separately in `followup-observations.json`. Some input
commands timed out after producing a visible result; the result was inspected
before continuing. No unchanged input was blindly replayed. Purchases, real
feedback submission, resume uploads and account deletion were not performed.

## Sidebar classification

| Entry | Observed result | Runner mapping |
|---|---|---|
| Jobs | Full Jobs page, Recommended/Liked/Applied/External views | Existing Jobs, saved jobs, Tracker and external jobs |
| Explore Beta | Full AI search page at `/jobs/explore`; History dropdown, feedback and contextual upgrade | Existing Explore page; new contextual Sprint promotion and Help walkthrough |
| Resume | Full resume library with primary/analysis state and add action | Existing Documents library and editor; contextual Help walkthrough |
| Profile | Full profile page; section navigation and edit actions | Existing profile and section editors; contextual Help walkthrough |
| Agent | Full Agent introduction, then a five-stage setup surface | Existing search assistant plus a five-stage explanatory walkthrough |
| Coaching | Full directory of paid coaching sessions with booking and introduction controls | No coaching marketplace added: Runner has no equivalent service |
| Interview | Full company/question discovery page; upgrade opens separate interview-pass promotion | Existing original practice library plus its contextual walkthrough; no invented paid question bank |
| Smart Job Autofill | Promotion dialog over the current route | New Autofill promotion, actual Runr extension-store link and connection guide |
| Messages | Reopenable modal, empty inbox in this account | New Messages & updates dialog linking to Tracker and real alert preferences; explicit absence of an in-app inbox |
| Feedback | Feedback/support form overlay | Local feedback-file form; explicit delivery limitation |
| Settings | Modal over the current page | Existing Settings modal retained; new Messages action selects its alerts tab directly |

## Interaction inventory

| Surface and trigger | Content, actions and destination | Dismissal / repeat evidence | Runner result |
|---|---|---|---|
| Pending Agent announcement over Jobs | Four benefit areas; trial CTA opens `/agent` | Close control visible. Initial/reloaded state captured; repeat after a fresh login, Escape and backdrop semantics not established | First ordinary Explore sidebar click opens Runner's introduction over the current page. CTA opens `/agent`; X, Escape, backdrop and Maybe later dismiss. Dismissal remembered per user on this device; Help can reopen it. This explicit policy is a Runner adaptation |
| Agent introduction | Explains assisted job search; setup CTA opens Confirm Profile. Later stage labels cover target role, market fit, Autofill and settings | Setup start verified; later stage completion not executed | Existing editable/savable search retained. Replayable five-step guide links to Profile, search, matching jobs, extension setup and alert settings. It does not pretend to complete those tasks |
| Jobs search and header upgrade | Title/company field in header; persistent Turbo action opens plan comparison without leaving Jobs | Plan comparison observed over Jobs; no payment completed | Compact search in the top header directly beside the upgrade action uses the existing autocomplete and query contract. Prominent header action opens existing API-backed Runner plans in a native modal. Paid users get Manage Runr Sprint |
| Explore upgrade strip | Trial allowance plus Upgrade opens an AI-search-specific promotion; its next CTA opens the general plan comparison over it | Both layers captured together; long-term repeat rules unknown | Explore Sprint opens contextual promotion; Compare Runr plans opens current plans. Closing plans returns to the promotion; closing that restores the entered search. Paid users open their plan directly. No fabricated free-message allowance |
| Plan comparison | Duration offers, free tier, feature allowances and feature information controls | Close visible; no checkout completed | Reuses `PricingPage` and its existing billing endpoints and offer IDs, error recovery, promo codes and manage-subscription actions. No reference prices or savings copied |
| Hidden Jobs button | Employer-discovery promotion with upgrade CTA, preview and an account-specific count | Close visible; persistence not established | First activation explains Runner's source filter; explicit CTA enables it. No charge or invented inventory count. It remains available on every plan. Help reopens its explanation |
| Jobs account checklist | Resume and extension rows expand inline. Extension offers enable and installed controls | Both rows expanded live; actual install detection not exercised | Existing account-owned resume, extension and LinkedIn checklist retained. Its completion continues to use actual state, without a coaching reward |
| Autofill sidebar card | Explanation and enable CTA | Reopened in the same session. CTA opened Chrome Web Store in a new tab; the modal stayed open. New-tab destination verified independently after a timed-out command | Enable Runr Autofill opens Runr's real store listing in a new tab and leaves the promotion open. Connection setup guide opens `/apply-extension` |
| Messages | Empty-inbox explanation | REA verified Escape, reopening and Close without route change | Reopenable dialog; links to Tracker and Settings alerts. It does not claim an operational message feed |
| Feedback sidebar / Explore feedback | Category choices, details, email follow-up checkbox, Cancel and Submit | Cancel verified. Delivery not tested | Category/details draft downloads as text; explicitly says it has not been sent. No email consent checkbox without a delivery service |
| Settings | Account/security, subscription, interview pass and alert sections | Overlay and Close observed; destructive actions not used | Existing Runner sections retained; no interview pass or external provider invented |
| Explore History | Dropdown near the page header | Empty dropdown opened; no historical session existed to restore | Existing local search history retained; walkthrough explains its device-local scope |
| Explore prompt examples and filters | Examples populate an AI search; All Filters, voice and send controls present | Initial and persisted prompt values captured. Voice permission and trial exhaustion not exercised | Existing examples, interpretation, criteria review and All Filters retained. No microphone UI added without a voice implementation |
| Resume Add | Upload modal with file-type/size guidance and Upload button | Independently captured. An immediate post-Escape snapshot still showed the modal; final Escape policy is not asserted | Existing document upload/editor flow retained; Help explains source and primary resume. No extra upload endpoint added |
| Profile banners | Privacy reassurance, profile completion/extension action, resume manager and LinkedIn update/refresh controls | Page inspected; this pass did not edit personal data | Existing profile and confirmed-save success ribbons retained; guide distinguishes URL updates from connection imports |
| Coaching promotions | Discounted sessions, booking controls, introduction videos and testimonials | Directory inspected. Booking, video playback, discount expiry and scheduler destinations not verified | Documented only; no coaching offer or urgency claim added |
| Interview upgrade | Separate company-specific and all-access pass offers | Independently opened from the upgrade banner; purchase destinations not followed | Original Runner practice remains accessible; Help explains local practice and device-local progress. No reference interview count, employer provenance or pass claims copied |
| Utility tooltips | Messages, Feedback, Settings and Autofill names appeared with sidebar interactions | These specific tooltips observed; all hover targets/timing not exhaustively tested | Native titles and accessible names on relevant help/utility controls; no fabricated delay claim |

No additional onboarding tour automatically appeared when visiting Explore,
Resume, Profile, Coaching or Interview in this already-onboarded account. That
does not establish what a new account sees. Runner's page walkthroughs are
explicitly opened from Help, with Back/Next/Done and destination links. They are
not represented as recovered Jobright first-account tours.

## Implementation and verification

`ProductGuidance` owns one native modal at a time, with a parent state for the
Explore promotion/plan comparison. Native dialogs provide focus containment;
Escape, the explicit close control and backdrop dismiss. Focus returns to the
opener, or to persistent header Help if the mobile opener disappeared. Route
changes clear guidance; ordinary dismissal keeps the page and search mounted.
Seen-state keys include the Runner user ID and a version. Storage failures retain
dismissal in memory for this visit. No server-wide first-visit state is claimed.

`ReferenceNavigation` provides utility overlays and the prominent plan action.
`JobsWorkspace` reuses the existing search component and source filter.
`ExplorePage` supplies the contextual promotion and Agent walkthrough opener.
`SettingsPage` accepts an initial tab so Messages opens alerts directly while
preserving the page underneath. Existing application, billing, resume and alert
services remain authoritative.

Verification uses the production frontend with mocked API boundaries, at desktop
and mobile widths. It covers first-click introduction, dismissal across reload,
replay and CTA; employer lookup/query; ribbon placement; search retention behind
plans; contextual promotion backtracking; actual Autofill destinations; alert-tab
navigation; feedback download; walkthrough steps/destinations; source-filter
activation; and checkout offer/error handling. Screenshots are retained with the
sibling evidence folder. Live Runner was inspected through REA before changes;
the deployed implementation was subsequently checked in the existing signed-in
Edge Runner tab. Live payment, email delivery and real extension installation
were not performed.

Final results: 212 frontend unit tests passed; ESLint and Vite build passed;
28 browser tests passed (16 guidance checks and 12 existing sidebar/external-job
checks across desktop and mobile). The configured real-Jobs production build
contract also passed. Search placement is asserted inside the top header, directly beside the upgrade action on desktop. The separate content ribbon was removed following the owner correction.

The existing Edge Runner tab additionally showed the local search ribbon,
first-Explore announcement and plan overlay with mocked APIs. It was restored to
`https://app.userunr.com/explore`. Its screenshots and `verification.json` are in
the sibling evidence directory. These initial local checks are distinct from the
deployment verification below.

A broader attempted run exposed obsolete company-card/filter and settings tests
expecting the former controls. Its interrupted logs are retained; no full legacy
browser-suite pass is claimed. Final successful logs are `final-check.log`,
`verified-browser-tests.log` and `final-production-contract.log`.

## Deployment and live verification

Code commit `6cc7108b88cc5050756f630dfc471958e7d6981c` is pushed to
`origin/feature/profile-jobright-20261202`. The frontend-only release at
`/srv/runr/releases/header-flows-6cc7108b/frontend/dist` was activated through
the existing deployment script's lock, build checks, nginx validation and public
release convergence check. The package includes frontend imports from
`docs/legal` and `backend/domain`; early incomplete packages failed before any
live switch. Package SHA-256:
`746a03946fc9d4f794d436a385c271432b93e9abac984eafdb341ef0d84fd01a`.
The public release endpoint confirms the code SHA. Its branch label retains the
older deployment script's release naming; the source branch is recorded above.
The API still runs from the preceding `jobright-parity-39683a2166f6` release.

At 06:01 CET, the existing Edge Runner tab verified the following against real
production APIs: desktop search directly before the Sprint action on the same
line; Nordex Group autocomplete and employer-filtered feed (HTTP 200); actual
plan offers; dismissal retaining employer selection and route; Help replay of
the assistant introduction; Escape dismissal; walkthrough Next; Autofill store
and setup links; Messages opening the actual alert preferences; feedback draft
disclosure; and paid Explore plan opening without losing the prompt. Mobile
390px checks verified the search stays inside the header, plans open and close,
and the page has no horizontal overflow. No browser page errors were recorded.
Screenshots were visually reviewed. The browser was restored to its original
dimensions and Explore, with temporary search text cleared.

The retained receipt is `deployment-verification.json`, with screenshots
`deployed-header-desktop.png` and `deployed-header-mobile.png` in the sibling
evidence directory. These final live checks used independent Playwright over
the same Edge CDP connection after REA capture cleanup stopped working; they are
not represented as REA captures. First-visit and free-plan branches were tested
locally, rather than with a new production account. No purchase or subscription
change was made. Alert settings explicitly reports sender configuration pending;
email delivery remains unverified. Store destinations were checked without
installing the extension. Reference-only uncertainties remain listed above.
