# Pre-application CV preparation — 2 December 2026

This release addresses the six gaps in the focused REA review: detailed CV quality
diagnosis, explainable alignment, guided repairs, a connected preparation flow,
account-saved tailored versions and usable final documents. Runr's established
job-alignment scoring formula is unchanged. Coaching and SMTP remain outside scope.

## Behavior

- The selected primary CV, or the CV passed from preparation/upload review, opens
  automatically. Upload extraction completes before parsed-content review, then
  the user can continue with the same job and CV.
- Quality analysis provides a grade, severity counts, section navigation, exact
  text anchors and explanations. Quick checks are deterministic; an optional Pro
  action reviews relevance, achievements and wording through DeepSeek. The quality
  grade is independent of profile match and selected-CV alignment.
- Each issue opens an editable repair panel with original wording, optional user
  evidence, an AI proposal and explicit acceptance/rejection. Rechecking uses the
  current document. Changed CVs invalidate old AI reviews. Undo preserves the first
  baseline, including when a repair is made before generation.
- Alignment exposes its existing weights and supporting CV text. Baseline/current
  comparisons use the same job requirements and formula. Generated changes can be
  rejected individually, while employers, dates and historical titles remain
  protected during automatic generation.
- Explicit account saves create separate, private candidate assets linked to the
  source revision and job/document hashes. Versions can be restored across browser
  storage resets. A stale baseline is rejected; older saved versions are labeled.
- PDF and DOCX are actual document downloads. PDF shares its HTML builder with the
  final export preview, includes clickable contact links and paginates through
  Chromium. DOCX preserves visible section order and remains editable. Contact
  phone numbers survive review and export.

## Provider and deployment

CV preparation defaults to `deepseek-v4-pro`, with explicit JSON output and thinking
disabled. A read-only production check confirmed the provider advertises that ID
and the configured DeepSeek account reports available balance. OpenRouter is not
used by this flow. Automated tests do not invoke paid providers.

`deploy/package-cv-preparation.mjs` packages a committed checkout, preserves public
authentication configuration, verifies the active runtime against its receipt and
hashes changed runtime files. The existing reversible overlay installer stages a
loopback API and checks ownership, quality, actual PDF/DOCX rendering, account save,
version readback and stale revisions using a temporary account. Its documents and
account are removed afterward. No real CV or application is modified by the probe.

API Docker/Render configuration includes the shared export module and Node renderer.
The stale Render migration declaration was aligned with the repository registry;
the VPS overlay does not change the live schema or acquisition workers.

## Verification

The first staging attempt stopped before activation when the storage endpoint
rejected signed metadata headers containing underscores. A second bounded provider
probe passed using hyphenated headers. The shared S3 adapter now normalizes names
before signing, covering CV uploads and editor saves, with collision regression
coverage. The active runtime remained unchanged during this diagnosis.

Validation receipts and screenshot journeys are retained in the adjacent mapping
directory under `preapply-implementation-2026-12-02`. They distinguish mocked UI
generation from real document rendering and production smoke checks.

The broad legacy browser run has six failures outside this change: Career Evidence
fixtures omit the required career profile, and the old Jobs cutover test expects
retired status copy. The affected page/fixture logic predates this release; the
focused CV/upload journeys pass on desktop and mobile. These tests were not weakened.
Docker Desktop is unavailable locally, so an image build was not run; the staged
VPS smoke exercises the actual Node/Chromium runtime before activation.
