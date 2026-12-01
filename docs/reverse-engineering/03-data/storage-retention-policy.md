# Persistent storage retention

The December 2026 disk incident was dominated by repeated acquisition payloads,
collection files, manifests and obsolete deployments. The current published
descriptions/JSON occupied about 53 MiB; repeated observations occupied 25 GiB.
See [the measured inventory](../../reports/runr-disk-incident-2026-12-01.md).

## Durable data and bounded diagnostics

| Data | Persistent policy | Reason |
|---|---|---|
| Unchanged source job | Reuse observation and evidence object; update availability/last-seen | Polling must not copy the description again |
| Collection membership | Small cycle/source receipt, seven-day terminal window; publication/import references pin it | Publication and review must still know which jobs were collected |
| Source archive | Semantic content key; remove collection date, relative posted age and local raw-file path | A later fetch does not constitute new source content |
| Observations | Newest per job/source, version/provenance/customer references, nonterminal cycles; redundant history 24 hours | Current evidence and reproducibility remain available |
| Posting versions | Current and one previous; all paid/customer references; seven-day grace | Meaningful changes and short rollback remain available |
| Collection cycles/tasks/requests | Seven-day terminal diagnostics; preserve referenced cycles and uncertain external outcomes; compact 30-day/all-time counters | Debugging and cost totals without indefinite task detail |
| Employer registry rounds | Seven days, latest two and active round; all-time completed-round counter | Resume active work and retain operating totals |
| Successful batch payload files | Remove after committed import; compact company receipt survives | Database/private evidence already owns useful source material |
| Failed batch payload files | Up to seven days, subject to a 1 GiB batch-directory budget | Bounded troubleshooting; receipt pins do not pin old raw files |
| Collection directories | Latest two, current work and registry receipts pinned; 24-hour normal window, 1 GiB soft cap excluding pins | Avoid accumulating equivalent raw/company/import copies |
| Manifests | Current/previous plus explicit runtime/recovery pins | Reproducible inputs and rollback |
| Releases | Effective runtime/config/process references, latest rollback; retire only archived releases | Preserve running code and recoverability |
| Export generations | Latest two; current canonical files remain | Downstream readers require current outputs |
| Ordinary logs | Journal 256 MiB/seven days; syslog/nginx 4 MiB rotations, at most seven, checked hourly | Operational diagnostics, approximately 500 MiB combined budget |
| Evidence garbage | Only unreferenced `private/catalog/evidence/`, seven days since first observed unreferenced | Age alone never invalidates current/paid evidence |
| Database backups | Two compressed local generations, seven verified PC copies per role | Recovery without unbounded failed uploads |

Current canonical identities, current usable posting payloads, customer-owned
records and paid facts have no blanket age-based purge. Expired identity records
still prevent rediscovery duplicates. The inventory's hypothetical 30-day expiry
projection is not an implemented deletion of customer or paid references.

## Installation and recovery

Install from an immutable `/srv/runr/releases/<release>` using the pinned Python
3.12.7 interpreter and `deploy/install_storage_policy.py --release <path> --enable`.
The installer creates database/object/file timers, a shared ingestion lock,
headroom checks, bounded log rotation, and daily combined database backups.
Legacy combined API/worker/acquisition-cycle/export runtimes are disabled and
gated by absent `/etc/runr/allow-retired-runtime`; the candidate API/customer
worker and independent acquisition services remain authoritative. Existing owner
pause markers, employer exclusions and provider settings remain authoritative.

All ingesters must receive `/etc/runr/storage-policy.env`. Garbage collection
holds the exclusive catalog lock while reading references and deleting objects;
ingestion holds its shared side through archiving and committing references.
The object timer uses the effective serving S3 binding. No original Cloudflare
credentials or configuration are embedded or changed by this policy.

`scripts/maintain_storage_policy.py` defaults to dry run. Apply requires a full
off-host database restore verification within seven days. Object deletion also
requires the verified initial evidence recovery archive. Fixed latest receipts
and cursor files live in `/var/lib/runr/storage-policy`; they do not create
unbounded per-run logs. Timers retry on reboot and after previous runs finish.

`deploy/storage_backup.py` takes online consistent snapshots of the serving,
LinkedIn, employer and registry SQLite databases. Snapshot and gzip headroom is
checked before starting. An unacknowledged old generation blocks further
accumulation. Failed backup units must be investigated, not ignored.

Install `deploy/install-storage-backup-task.ps1` on the owner's PC, specifying the
canonical project root. It validates Python 3.12.7, copies the receiver into the
user's stable Runr ops directory, and registers a hidden daily 06:30 local task.
The PC must be available with the owner's user session and existing SSH key;
StartWhenAvailable catches up after sleep. The server runs the combined backup
at 03:30 UTC. The receiver checks transport and plaintext SHA256, restores the
whole database, runs integrity/foreign-key checks, then acknowledges it.

`scripts/archive_vps_history.py` streams explicitly selected immutable history
off-host, verifies transport SHA256 and the complete tar/gzip readback, and writes
a recovery receipt. It never removes source files. Retirement is a separate
operation after reference checks. Private recovery archives and production data
must not be committed to Git.

Deleting rows makes SQLite pages reusable; reclaiming filesystem bytes requires
a separately verified compaction and brief database switch. Compare published
IDs/content, customer records, current source evidence and integrity before and
after switching. Keep the prior inode until live verification and recovery pass.

## Verification

Use the project venv, Python 3.12.7:

```powershell
.venv\Scripts\python.exe -m pytest -q tests/test_persistent_storage_policy.py tests/test_catalog_storage_writers.py tests/test_catalog_storage_evidence.py tests/test_catalog_storage_retention.py tests/test_database_migrations.py
```

Confirm effective systemd bindings, enabled timers, backup acknowledgements,
public readiness, worker state and catalog/customer invariants after deployment.
Measure actual post-compaction sizes before publishing growth estimates.
