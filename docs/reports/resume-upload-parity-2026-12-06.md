# Resume upload: reference flow and worker storage repair

## Runtime observation

On 6 December 2026 the existing Edge session at CDP port 9334 was used to upload
the owner's new PDF in Jobright and reproduce the same-file failure in Runr.
REA passive page evidence: `ev_ceed5ea646d12d1a20e18aa5d1bfa5c2df5c39876514acfa938205c7b476e8d3`.
CDP actions, screenshots, selected DOM/CSS and request/status evidence are retained
outside Git in the adjacent mapping directory, `cv-upload-parity-2026-12-06`.

Jobright's Add Resume opens a centered 640px white dialog with 24px corners,
Inter typography, an 88px upload illustration, PDF/Word/10MB guidance and a black
240x40px Upload button. Selecting a file starts upload immediately. File picker
cancellation leaves the dialog intact. Processing replaces it with Analyzing Your
Resume, a 480x4px green two-segment indeterminate bar (2.1s animation, second segment
delayed 1.15s), a browsing tip and Continue Browsing / Cancel Upload buttons.
Continue Browsing hides the dialog; the pending row remains disabled and another
upload is disabled. Completion automatically opens Upload Success with a 128px
illustration extending above the dialog, Resume Name / Target Job Title fields,
and View My Resume / Update to Profile buttons. View opens the uploaded editor.
Cancel Upload removes the pending row without a second confirmation. Two temporary
reference duplicates were used for cancel/background observations and removed;
the first completed new PDF and the pre-existing primary resume remain.

The reference failure styling was inspected but a reference processing failure
was not induced. The Update to Profile button was observed but not clicked in
Jobright, so its exact confirmation/overwrite behavior remains unverified.

## Failure diagnosis

The serving API already had the portable S3 metadata-header fix, while the
customer upload worker still ran an earlier storage adapter. The PDF upload
succeeded, extraction ran, and writing its Word companion failed. A bounded
write/read/delete diagnostic using the worker's actual selected storage returned
`InvalidRequest: signed header x-amz-meta-asset_id is not present`. The proxy drops
underscore headers. The existing corrected adapter changes these names to
hyphenated headers before signing. This release installs that exact adapter into
a clone of the existing worker runtime, without changing its other source files,
data paths, storage endpoint, credentials, timers or acquisition configuration.

The live worker also reported depleted Gemini credits and used local PDF text
extraction. The storage failure is independent of that fallback. Render/Turso
configuration probes are not treated as proof of the current VPS customer stack.

## Implementation

`ResumeUploadProvider` lives above the application route boundary. It owns file
selection, validation, asynchronous upload, polling, browsing, cancellation,
reload recovery and the success form. The pending asset/status URL survive a
reload in session storage; CV bytes are never stored there. The dialog uses the
reference illustrations and measured styles, with Runr named in the browsing tip.
Keyboard focus is contained and restored; reduced-motion users get a static bar.

Resume uploads from Documents use this flow. The independent letter upload
behavior remains available. Completion refreshes the document library. Cancel
deletes only the pending asset from this upload; a ready deduplicated asset is
not deleted by a late cancel during the initial POST. Failed polling stops and
offers upload/recovery actions. No artificial success or fake percentage is used.

`PUT /documents/assets/:id/details` is authenticated and ownership scoped. It
requires a ready CV, validates the friendly name and target title, and preserves
the original bytes, extracted text and parsed profile. View My Resume saves these
details and opens the review editor. Update to Profile explicitly imports the
parsed profile using the existing profile merge rules and opens Profile. This
write uses the same fresh user snapshot as the resume-details write, preserving
the worker's ready asset and other account metadata.

Live acceptance also exposed stale authentication snapshots immediately after
worker completion: upload polling saw ready while the details endpoint still
saw the earlier failed asset. Document reads, editor writes, uploads and deletion
now reload that authenticated user's current repository record before operating
on assets. This is a scoped read; no global user/document scan is introduced.
Regression coverage supplies an old authentication identity and asserts that the
current worker-persisted profile is used for details, editor access and import.

## Verification and release

- 26 focused Python tests and four subtests passed: storage header normalization,
  metadata collisions, ownership/readiness validation, field limits and source
  preservation.
- Eight browser cases passed across desktop and mobile: successful background
  completion and details save, cancellation without late success, invalid-file
  validation, failed extraction recovery, reload recovery, profile import and
  a late cancel that must not delete an already ready identical upload.
- Reference and reconstructed initial/processing/success screenshots were captured.
- The release packager hashes committed files, retains live public auth/build
  configuration, and checks runtime baselines. The installer clones the current
  API/worker, applies only the scoped modules, tests the real storage roundtrip,
  stages a loopback API, and retains rollback roots/configuration.

Production acceptance requires a fresh upload of the owner's unchanged PDF,
ready status, original-byte hash verification, persisted detail readback and
editor access. The external evidence receipt records the actual deployed revision
and the outcome; local/mock checks alone do not establish production completion.

Live acceptance completed: the owner's PDF reached ready through the repaired
worker, processing continued while navigating to Profile, the completion dialog
opened automatically, details saved with HTTP 200, and the editor opened at
revision 0. Downloading the stored original returned the same 187,298 bytes and
SHA-256 as the local input. Final styling checks measured the 640x444px initial
dialog, 80% black backdrop, no dialog shadow, reference close artwork and the
upload-specific green animation. Deployment/version receipts are in the external
evidence directory. The owner profile was not overwritten during live QA.

Resume-section uploads now create a distinct record/object for an already ready
identical PDF, matching Jobright's separate row and independent cancellation.
Its explicit independent-upload marker keeps that row visible rather than
collapsing it through the older document-library duplicate display filter.
An identical failed upload is still reused for repair. Other upload entry points
retain their content-hash reuse behavior. Deleting a pending resume also requests
cancellation of its run only after checking both the run's user and asset IDs.
The dialog tolerates older ready duplicate responses whose top-level status says
queued; a late cancellation must preserve that already saved CV.
