# Runr disk outage and retained-data inventory — 1 December 2026

Investigation began at approximately 10:15 UTC (11:15 Berlin). Public readiness
returned HTTP 500 with `disk I/O error`. The 193 GiB root filesystem had zero
available space; inode usage was only 16%. SQLite shared memory was three bytes.
Kernel logs repeatedly reported `No space left on device`. No hardware I/O error
was found in the filtered logs; this does not constitute a hardware audit.

## Retention inventory

Live sizes rounded in GiB, before offloading. Parent/child totals overlap.
An operational purpose does not justify keeping every historical copy forever.
No legal retention requirement was established.

| Information and location | GiB | Age, purpose and current assessment |
|---|---:|---|
| Employer batches: `/srv/runr/ops/employer-focus-20261113/rounds` | 48 | Nov 13–Dec 1; about 7,300 directories of raw job records, company results, import JSONL and request receipts. Source traceability/replay. Collector retains records but deletes later HTTP caches. No age/size bound for records; repeated sources accumulate. |
| Source manifests: `/srv/runr/shared/inputs/manifest-generations` | 39 | Sep 28–Dec 1; about 245 real generations plus active symlink. Immutable inputs/evidence support reproducibility and rollback. Refresh never prunes history. Some older paths remain referenced. |
| Serving DB: `/var/lib/runr/customer-candidate-db/backend.sqlite3` | 28.9 | Required live customer/catalog data. File size is not a measurement of live payload versus reusable SQLite pages. No table-size audit or VACUUM performed. |
| Deployment code: `/srv/runr/releases` | 12 | Mostly Oct–Nov releases, built frontends and dependencies. Running targets and shared dependencies are required. Historical releases need reference checks before retirement. |
| Scraper state: `/srv/runr/state` | 12 | Active discovery/deduplication and registry data, plus history. Includes the pre-cleanup copy below. Active state must be preserved. |
| Local object storage: `/var/lib/runr-temporary-storage` | 8.9 | Since Nov 13: 6.9 GiB data and approximately 2 GiB metadata. Active replacement S3 storage. Cannot retire before verified copy-back. Original Cloudflare settings/probes were not changed. |
| Acquisition checkpoints: `/srv/runr/backups` | 7.4 | Recovery copies. Documented policy is two verified local/seven remote generations; current compliance and remote availability are not certified here. |
| Pre-cleanup LinkedIn DB inside state versions | 6.8 | Oct 8: `master_linkedin_jobs_state.db.before-storage-cleanup.db`. Historical physical-cleanup rollback. No indefinite hot-disk need established. Preserved. |
| Acquisition DB: `/var/lib/runr/acquisition-data/backend.sqlite3` | 6.5 | Separate earlier acquisition/catalog database. Needs service/authority reconciliation before retirement. |
| Canary/pre-rollout DBs inside employer-focus ops | 4.1 | Nov 13 test and rollback snapshots; not the serving DB. No indefinite hot-disk need established. |
| Quality evidence: `/srv/runr/ops/job-quality-20261113` | 3.9 | Nov 13 onward: availability rounds and repair/source coverage evidence. Needs bounded historical retention. |
| Migration dump: `/home/runradmin/runr-dev-full-20261010.sql.gz` | 3.2 | Oct 10 Turso migration recovery source. About 52 days old; no indefinite hot-disk need established. |
| Interrupted backup: `/var/lib/runr/customer-backups` | 2.3 | Nov 13 temporary snapshot and gzip. Failed temporary work, not intentional long-term retention. Preserved pending backup reconciliation. |
| CSV outputs: `/srv/runr/exports` | 2.1 | Current/previous outputs support downstream consumers. Not all historical copies need to remain local. |
| Logs: `/var/log` | 1.5 | Recent operational/security diagnostics, after the first recovery step. One rotated syslog preserved off-host before removal. |

Employer-focus operations totalled 53 GiB; all operations 58 GiB; `/srv/runr`
130 GiB; `/var` approximately 50 GiB; `/opt` 5.6 GiB.

## Recovery and prevention

- Streamed rotated `/var/log/syslog.1` into a local gzip archive. Decompressed
  local SHA256 matched remote original before removing the remote duplicate:
  `f25c893a3bc277a811bc954d163cf6c0384d37a75de21cbbe98948b2862cb56c`.
- Restarted candidate API and customer worker together. SQLite rebuilt its
  32 KiB shared-memory file. Public readiness recovered to HTTP 200 and the worker
  was active. This is not a full database integrity audit.
- Installed `deploy/check-storage-headroom.py` root-owned at
  `/opt/runr-ops/check-storage-headroom.py`. A systemd `ExecCondition` skips
  priority-employer, job-availability and acquisition-manifest-refresh batches
  below 8 GiB free; existing timers retry normally. Owner pauses, scope and timer
  intervals remain unchanged. Serving API/worker have no such condition.
- Selected 124 unreferenced immutable manifests before November 1, excluding
  active symlink targets and paths referenced in `/etc/runr`, systemd or nginx.
  Source files total 17,494,768,360 bytes (16.3 GiB). The incident helper streams
  an archive off-host, verifies every member's SHA256, then rechecks original
  hashes/timestamps and active pointers before removing local copies. Completion
  was verified by `manifest-prune-completed.json`: 394 files preserved in a
  2,538,747,246-byte off-VPS archive, SHA256
  `6a5f011e7d547028988bd04628bcc983ffbb5fef13ba35d866755c87e1beaf2d`.
  Root free space subsequently reached 17 GiB, with public readiness HTTP 200.

Guard validation exercised allow/deny boundaries locally and deny on the live
low-space filesystem. No dependencies added. Both interpreters: Python 3.12.7.
The 8 GiB reserve reduces recurrence from background batches; it is not a full
ongoing archive policy. Customer writes can still consume disk. The existing
48 GiB storage-budget warning remains enabled.

## Evidence and limitations

Private local evidence is in `outputs/incident-disk-20261201/`: rotated-log archive,
operation scripts, `manifest-inventory.json` with per-file hashes/timestamps,
`manifests-before-20261101.tar.gz`, `manifest-archive-verified.json` and
`manifest-prune-completed.json`. Archive/receipts appear only as their steps finish.
Do not commit private archives or raw logs. Restore required generations into an
isolated directory and verify inventory hashes before restoring original paths;
never bulk-extract over the active manifest.

Latest locally recorded successful customer backup: Nov 12, 03:31 UTC. Current
backup unit reports failure. Its script requires DB size plus 8 GiB free and
refuses previous temporary files. Fresh daily backups need snapshot/storage
reconciliation; this incident does not certify new backups.

Browser host was unavailable. Native window inspection worked, but selecting the
Runr tab failed with `coordinate input geometry is unavailable`. Authenticated
UI acceptance is not claimed; public readiness and service state are checked.

## Why the visible app is much smaller

The live catalog head contains 1,315 memberships. There are 17,014 canonical jobs
(10,677 active and 6,337 expired), 20,000 posting versions, 697,830 observations,
231,861 acquisition tasks and 26,404 cycles. Only two publication headers and
4,320 total membership rows remain, so old publication membership is not the
main growth source in this database. Four owner/test workspaces and 71 runs are
not evidence of a paying customer base.

Current descriptions plus JSON payloads for the 1,315 published jobs total
55,403,261 bytes (52.8 MiB), excluding indexes, AI results and other tables.
Current descriptions/payloads across all 17,014 jobs total 894,415,952 bytes
(853 MiB). The latest 2,000 observations average 35,777 characters of normalized
JSON plus 1,681 characters of reference JSON each. These character-length
samples are not an exact whole-table disk measurement.

For 10,000 recent observations, only 5,782 distinct job/content-hash pairs exist;
4,218 are repeats within that window. The full-catalog distinct-count query was
time-bounded and interrupted; do not extrapolate an exact global duplicate count.
Nov 30 produced 43,072 observations despite only 1,315 current published jobs.

The collection directory contains approximately 1.805 million raw-record files:

| Files | Allocated GiB | Logical bytes |
|---|---:|---:|
| Raw job records | 24.81 | 22,914,181,802 |
| Company result JSON | 10.81 | 11,524,386,087 |
| Focus import JSONL | 9.81 | 10,459,911,634 |
| HTTP cache remnants | 1.10 | 1,154,170,198 |
| Request logs | 0.71 | 745,446,701 |
| Other files/directories | 0.14 | 33,756,466 |

This is multiple representations of source material across a continuously
repeating collector, not a count of unique publishable jobs. Small-file block
rounding alone adds roughly 3.5 GiB to the raw-record directory. Nov 30 retained
2,792,358,447 logical bytes across 116,307 files, approximately 2.6 GiB/day before
block-rounding overhead. History is retained regardless of whether the jobs are
eventually eligible for the public app.

The selected local S3 bucket lists 690,971 objects, all under catalog evidence;
their compressed bodies total 5,791,499,689 bytes (5.39 GiB). There are no listed
customer-document objects in that bucket. This does not inspect unavailable
original R2 objects or historical deleted object versions. The local store uses
8.81 GiB including object-block allocation and approximately 1.96 GiB metadata.
Nov 30 alone added 43,072 catalog evidence objects / 363,280,528 compressed bytes.

An exact three-observation sample proved stable job content unchanged while all
three evidence object keys differed. Comparing two archived envelopes showed
only these differences:

- `raw_payload.date_collected`
- `payload.date_collected`
- `payload.source_timestamps.posted_age_hours`
- `payload.normalized_source_metadata.source_timestamps.posted_age_hours`

`archive_catalog_evidence` hashes an envelope including those volatile fields;
`stable_content_payload` separately computes job identity/content stability.
Consequently content addressing does not stop per-fetch evidence growth. This
requires a semantic archive key plus separately stored compact collection
metadata, not simply moving the same excess from SQLite into object storage.

## Recommended storage policy — proposed, not applied

The owner requested recommendations and growth analysis. Beyond outage recovery,
the 8 GiB guard and verified old-manifest offload, no new purge/retention policy
was applied during this investigation.

1. On unchanged job content, update last-seen/availability and compact aggregate
   counters. Do not append full observations, raw objects or per-field evidence.
2. Keep current usable jobs and paid validated AI facts. Store a new version only
   for meaningful content changes. Keep one previous version for short rollback;
   preserve any specifically referenced owner document/tracker/run records.
3. Apply country/title/role gates before durable payload retention. Rejections
   need compact reason/hash/count evidence; keep full failed examples briefly,
   not every out-of-scope source vacancy forever.
4. Successful collection files are transient: remove after committed import and
   verified source persistence; at most a 24-hour diagnostic window. Retain failed
   batches up to seven days, bounded by a size cap. Current source originals remain
   retrievable by semantic content hash. Stop storing equivalent raw/company/import
   copies for every later batch.
5. Keep current and previous valid manifest generations, plus explicitly pinned
   recovery inputs. Keep running releases and one rollback release; share stable
   dependencies and do not repeatedly copy frontend build dependencies/artifacts.
6. Preserve one verified off-VPS recovery snapshot before retiring old canary,
   pre-cleanup, migration and unused acquisition databases. Check authority and
   references first. Retain two compressed local / seven remote verified backup
   generations; investigate upload failures rather than accumulating failed copies.
7. Bound ordinary logs to seven days and roughly 500 MiB; keep aggregate metrics
   separately. Bound CSV outputs to current/previous generations. These limits
   supplement the main fix; logs are a minor share of the incident disk usage.
8. Garbage-collect only unreferenced evidence after a grace period. Never expire
   current source evidence merely by age while a live posting/AI decision needs it.

Before launch, a reasonable planning budget is a 2–5 GiB hot application database
and 25–40 GiB total host usage, including active code/runtime, producer state,
compressed backups and bounded source evidence. These are proposed budgets, not
measured post-purge results or a guarantee. Referential-safe cleanup and a later
compaction/rebuild must establish the actual minimum. SQLite row deletion alone
does not reduce the on-disk database file.

Growth should depend on distinct new/changed jobs, not polling count. For planning,
budget 100–150 KiB per new job/version including its bounded metadata/evidence:
100 per day is approximately 0.3–0.4 GiB/month; 1,000 per day approximately
2.9–4.3 GiB/month, before expiry. With 30-day expiry for unreferenced expired jobs,
that becomes a rolling working set rather than indefinite linear accumulation.
Actual measurements after implementation should replace this assumed per-job
budget. Ordinary customers and documents would add separate usage later.

Evidence: `database-counts.jsonl`, `recent-duplicates.jsonl`,
`history-inventory.jsonl`, `object-inventory.json`, `growth-inventory.jsonl`,
`evidence-duplicate-proof.jsonl` and `database-inventory.jsonl` in the incident
directory.

## Completed database page audit

SQLite `dbstat` measured allocated b-tree and overflow pages in a read-only scan.
The initial file used 28.873 GiB and had only 460 reusable pages (1.8 MiB), so
this is retained data rather than a large already-deleted free-page backlog.
Counts and page measurements are snapshots taken during the same investigation,
not a frozen export; small live-write differences are expected.

| Database allocation | GiB | Share / purpose |
|---|---:|---|
| `job_source_observations` | 25.150 | 87.11% of database; per-cycle snapshots, including large normalized payloads. Main database growth source. |
| Six observation indexes | 0.577 | Lookup/history/uniqueness support for the same observation rows. |
| `job_posting_versions` | 0.986 | 20,000 meaningful posting versions, versus nearly 698,000 observations. |
| `acquisition_field_provenance` | 0.725 | Source-supported field decisions. Preserve current useful evidence; bound superseded history. |
| `acquisition_rule_outputs` | 0.412 | Normalization/rule evidence. Preserve current decisions; deduplicate unchanged results. |
| All remaining tables, indexes and page overhead | 1.023 | Includes descriptions/AI, company profiles, tasks, canonical jobs and owner/test application data. |

Thus repeated observations and their indexes use about 25.73 GiB (89% of the DB).
Descriptions intelligence itself uses 0.154 GiB, filter intelligence 0.0285 GiB,
canonical jobs 0.0155 GiB, and task rows 0.0815 GiB. Publication history and
ordinary customer/test runs are not the dominant allocation.

Recent collection activity inserts roughly 39,000–48,000 observations daily.
At the measured recent approximately 37 KiB observation payload sample, this
implies about 1.3–1.7 GiB/day of observation JSON before indexes and other work.
Nov 30's files added 2.6 GiB logical, and catalog evidence added 0.34 GiB compressed
objects plus storage overhead. These are separate copies, so their growth adds
up. The manifest refresh independently appends roughly 0.15–0.19 GiB per refresh.
The exact future rate depends on successful batches, source changes and failures;
the low-space guard now suppresses some batches rather than allowing disk exhaustion.
