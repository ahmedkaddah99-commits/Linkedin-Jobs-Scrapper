# LinkedIn refresh investigation and profile feedback — 2026-12-03

The Jobs catalog banner has been removed, including its unused styles. Feed
loading and actionable failure/Retry remain. Profile section and LinkedIn URL
saves now display a top-centered green notification after a confirmed settings
save. Failed saves retain their drafts and never produce success feedback.

The notification follows Jobright's observed message presentation: 24px top
offset, 12px padding, 8px radius, #7df5cd background and a green-tinted shadow.
The reference CSS is published at
https://static.jobright.ai/_next/static/css/7082fcfcd54f4f14.css.
Runr uses its own component and operation-specific messages. Saving a URL does
not claim to import contacts or refresh externally fetched profile information.

## Observed difference

REA exercised Jobright's Profile Refresh while the page had no available
extension messaging bridge. It completed with a green notification. Clean trace:
`ev_b8f2de16287ec9741d1a93b1d47894d31d6891818a417ae1bf3c91c0f41afd9b`.
The request was `POST /swan/profile/refresh-linkedin`, HTTP 200, followed by
authenticated user/profile readbacks. Its published JavaScript sends a
`linkedinUrl` field, accepts a true success/result response, reloads stores,
and presents the notification. This establishes a server-side refresh API; it
does not establish its server's data source, cache policy, or access to private
LinkedIn connections. A separate response-body capture exhausted its retention
budget; the conclusion uses the clean metadata trace and published source.

Runr's previous Refresh instead invoked `RUNR_WEB_SYNC_LINKEDIN_CONNECTIONS`
through `frontend/src/lib/linkedinSync.js`. The extension's background handler
reads the signed-in LinkedIn connections page and imports contacts through
`/assisted-apply/extension/linkedin-connections`. That is a different operation
and requires an enabled, connected extension and a signed-in LinkedIn tab.
Enabling it once does not allow new browser reads while it is disabled.
Previously stored contacts remain available to job-specific contact matching.

Runr has no equivalent extension-free LinkedIn profile refresh backend. This
release does not invent a successful refresh or imply that saving a URL invokes
one. Controls distinguish Update URL from Import connections/Sync connections,
and explicitly describe the extension requirement. The prior report's network
refresh description referred to Runr's import, not Jobright behavior.

## Verification and evidence

Desktop/mobile browser regression checks cover successful profile saves,
failed-save drafts with no success notification, notification styling and
dismissal, URL saves, extension success/error boundaries, catalog loading with
no banner, and actionable feed failures. Browser API and extension boundaries
are mocked; they do not prove a live extension scrape.

Private traces, screenshots, source findings, deployment receipts and test logs
are retained beside the original capability mapping in
`linkedin-refresh-2026-12-03`. Do not publish account-bearing raw captures.

Release `39683a2166f6a3ed22173533eec5514cb1048de7` is live and verified.
All 26 desktop/mobile browser checks passed, followed by six focused final
layout checks after the CSS cleanup. ESLint and the production build assertion
passed. Staging and production smoke passed. Live UI verification observed an
HTTP 200 unchanged-value profile save, the green notification, automatic
dismissal, and no catalog ribbon. Profile values were identical before/after.
Final passive REA evidence: `ev_11c7c0b01dbc672991425de8ff1b19e1e67ae6d0fd15caec1df905930c54eaec`.
