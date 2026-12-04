# Reference promotion campaign — 2026-12-04

Runr now includes the observed Thanksgiving campaign: 60% off the three-month
offer, a 40px countdown banner, a centered 560px sale dialog, three benefit
cards, and a full-screen pricing review. Banner clicks open pricing directly;
the automatic popup's primary and details buttons also open pricing before
checkout. Closing a popup does not dismiss the banner. Native dialogs preserve
keyboard navigation, Escape, backdrop dismissal and focus restoration.

## Reference evidence

REA inspected the live authenticated Jobright recommendation page, including its
already-open Thanksgiving Sale dialog. Retained page evidence:
`ev_8c078112fb91de9533e5823411f2877b51bb27e473984b98ffc5f2b8e2076f60`.
Published JavaScript and CSS corroborate the 24-hour popup cooldown,
account-backed display history, daily banner dismissal, first recommendation
visit and later application/tailoring/autofill/return triggers. Actual React
countdown props establish the end date: `2026-12-07T07:59:59.000Z`.

REA replay `ev_6796e06ff6437c9c96dc360e6a8c9d568cfabf5dea8df5d3f962942e2fd178a1`
completed the banner click. Waiting for the sale dialog then timed out because
the click opens pricing instead. The pricing state was independently observed
and captured; this replay is incomplete, not evidence that the details button
was exercised. One initial screenshot timed out; increasing only its command
deadline after bringing the page forward recovered capture.

The current free-account purchase campaign is reconstructed. Jobright also has
separate new-account trial and paid-member variants; Runr's existing free/paid
plans do not implement those subscription models. No claim is made about
Jobright server internals, unseen campaign audiences or statistical uplift.

## Configuration and delivery

`backend/application/promotions.py` reads server-owned campaign definitions from
`sales.campaigns.v1` in the existing config store. Missing configuration uses the
observed campaign; an explicit empty array disables campaigns. Definitions hold
copy, benefits, dates, discount, audience and popup delay. Current paid product
terms remain Runr's catalog: 60% applies to its three-month price, rather than
substituting Jobright's product price.

Authenticated `GET /promotions` returns the eligible campaign and account
delivery state. `POST /promotions/events` accepts bounded event, placement and
trigger values. It cannot change definitions or choose another account.
Account delivery keys hash the authenticated user ID. SQLite claims acquire a
write lock before reading so competing tabs cannot both claim a popup.
Daily banner dismissal and 24-hour popup cooldown survive reload and another
device. Best-effort analytics do not determine display eligibility.

`promotion_banner_shown`, `promotion_popup_shown`, `promotion_close_popup`,
`promotion_dismiss_banner`, `promotion_offer_clicked`, `promotion_details_clicked`
and `promotion_action` enter the existing authenticated analytics store with
campaign, placement and trigger. This supplies campaign attribution for a later
sales dashboard. No sales administration interface is introduced in this task.
The frontend refreshes campaigns periodically and on focus, queues automatic
offers behind existing dialogs, and hides expired or ineligible campaigns.

Help and walkthroughs includes **Preview current promotion**. Authenticated
`GET /promotions/preview` reads presentation without delivery writes, impression
events or checkout eligibility. This makes the current free-account campaign
reviewable on the owner's existing Sprint account. Normal paid-account targeting
and checkout restrictions remain in effect. Preview requests respect dismissal
and route changes while loading.

Campaign checkout uses the existing `/billing/checkout` route. The server
resolves campaign plan, duration and coupon; client-supplied prices or coupons
cannot override them. The discount is scoped to the first quarterly payment.
Normal checkout paths retain their existing behavior.

## Payment provider boundary

Live read-only inspection found the payment gate disabled, a Creem test key,
no canonical quarterly product mapping and no `THANKSGIVING60` coupon. Product
and coupon discovery succeeded with the pagination described in
[Creem's API documentation](https://docs.creem.io/skills/creem-api/REFERENCE).
The existing generic discount-list wrapper uses obsolete parameter names; this
investigation used the documented read parameters without changing that wrapper.

Creating the required test product was attempted under the owner's request to
connect this offer. Creem returned HTTP 403 with a missing-scope error. No product,
coupon, checkout, charge or subscription was created, and no payment gate or
environment was changed. Payment completion requires a product-management key
or provider-dashboard setup. The app preserves its actionable payment error.
The UI/delivery implementation must not be reported as a verified paid flow.

Private source captures, measurements, provider receipts, screenshots and release
evidence are retained beside the original capability mapping under
`promotions-2026-12-04`. Raw account-bearing captures are not public assets.

## Verified release

Release `8df7b2533633ac7831e766d46378fef601ec0260` is live. Fourteen desktop/mobile
browser journeys, 214 frontend unit tests, fifteen focused backend/plan tests,
ESLint and the production build assertion pass. Staging and production smoke
both pass, including disposable-account campaign delivery, duplicate popup
claims, dismissal readback, existing documents and Applied history.

Live browser verification used the same `runr_backend` Clerk JWT template as
the frontend. The owner's actual app account has Sprint access and is excluded
from this free-account campaign. Its read-only preview rendered the 560×480 CSS
pixel popup at x=356/y=58 in a 1272×596 CSS viewport, matching the reference
measurements. Screenshots are 2544×1192 physical pixels. Pricing review loaded,
existing-paid checkout remained disabled, and zero profile or campaign delivery
writes occurred. No real payment success is claimed.

Final passive REA evidence:
`ev_42286d7197830537effc8d3f3654d72a8715745a6b6b3ff04b6bf3a337c55704`.
`rea-evidence.json` checkpoints ten records. `review.html`, live screenshots,
provider readiness/403 receipts, logs and deployment receipts accompany it.

## Independent ribbon preview

Added **? ? Preview promotion ribbon** alongside the popup preview. Paid accounts can inspect the identical top ribbon (gift, countdown, offer CTA and close control). Preview offsets the shell by 40px and opens pricing in preview mode without changing campaign delivery or creating checkout. Closing restores the original shell position. Desktop and mobile browser coverage verifies both preview paths.

Ribbon alignment correction: use the reference 16px close-mini SVG, centered in a 24px button at 50% banner height with zero padding. Header Sprint icon now follows the reference 4px leading inset and 4px gap, centered in the 32px neon button. Desktop/mobile browser assertions cover both centers and leading inset.
