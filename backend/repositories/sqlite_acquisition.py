from __future__ import annotations

import hashlib
import json
import os
from math import ceil
from time import monotonic
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from backend.domain.models import utc_now_iso, utc_plus_seconds
from backend.domain.company_identity import (
    canonical_entity_kind,
    canonical_profile_status,
    canonical_url_lifecycle,
    canonical_url_type,
    classify_company_link,
    name_key,
    structural_url,
)
from backend.application.company_reconciliation import build_url_reconciliation_report
from backend.acquisition.network_policy import hostname_for_url
from backend.acquisition.job_publication_completeness import validate_job_for_publication
from backend.acquisition.job_page_evidence import employer_page_needs_verification, generic_employer_non_job_reason, is_navigation_title
from backend.acquisition.phase_g import (
    applicant_source_gate,
    has_applicant_evidence,
    is_portal_target,
    normalize_applicant_snapshot,
    portal_audit_gate,
)
from backend.acquisition.quality import (
    DIRECT_APPLICATION_CLASSIFICATIONS,
    canonical_employer_name,
    classify_job_url,
    company_name_key,
    completeness_rules,
    normalize_job_for_ingestion,
    posted_age_hours,
    source_employer_name,
    stable_content_payload,
)
from backend.acquisition.publication import (
    DEFAULT_PUBLICATION_POLICY_VERSION,
    PUBLICATION_ORIGINS,
    RestorePublicationConfirmation,
    StalePublicationHeadError,
    get_publication_policy,
)
from backend.acquisition.storage_payload import compact_job_payload, compact_catalog_payload, hydrate_description_aliases
from backend.acquisition.storage_evidence import archive_catalog_evidence, create_catalog_evidence_storage, _semantic_payload
from backend.acquisition.unified_mapping import UNIFIED_RULE_VERSION
from backend.database.connection import database_target_info
from backend.domain.job_identity import canonicalize_url
from backend.repositories.sqlite_core import _SqliteStore
from backend.acquisition.catalog_storage_policy import catalog_writer


class AcquisitionLeaseLostError(RuntimeError):
    """Raised when a worker writes after its cycle/task lease was fenced."""


class CatastrophicPublicationDropError(RuntimeError):
    """Raised before a publication would replace a healthy catalog with a tiny one."""


PUBLICATION_DROP_GUARD_MINIMUM = 100
PUBLICATION_DROP_GUARD_RETENTION_RATIO = 0.20


def _catalog_storage_payloads(job: Mapping[str, Any], raw_job: Mapping[str, Any] | None = None, *, storage=None):
    """Archive first, then project; failure cannot discard the only source copy."""
    reference = archive_catalog_evidence(job, raw_job, storage=storage)
    payload = compact_catalog_payload(job, storage_evidence_key=reference['storage_evidence_key'])
    payload.update(reference)
    from backend.acquisition.listing_visibility import listing_visibility
    payload['listing_visibility'] = listing_visibility(job, raw_job)
    payload['catalog_storage_version'] = 1
    raw = {**reference, 'catalog_storage_version': 1}
    if isinstance(job.get('application_destination'), Mapping):
        raw['application_destination'] = dict(job['application_destination'])
    return payload, raw


def _reusable_source_observation(connection, target_id, external_id, content_hash):
    """Reuse current source content across polls; presence has its own state row."""
    row = connection.execute('''SELECT o.observation_id,o.payload_json,o.raw_payload_json
        FROM job_source_observations o
        JOIN canonical_jobs j ON j.canonical_job_id=o.canonical_job_id
        JOIN job_posting_versions v ON v.version_id=j.current_version_id
        LEFT JOIN acquisition_version_quality q ON q.version_id=v.version_id
        WHERE o.target_id=? AND o.external_job_id=? AND o.content_hash=?
          AND COALESCE(NULLIF(q.stable_content_hash,''),v.content_hash)=?
        ORDER BY o.observed_at DESC LIMIT 1''',
        (target_id,external_id,content_hash,content_hash)).fetchone()
    if row and _decode(row['payload_json'], {}).get('storage_evidence_key'):
        return dict(row)
    return None


def _has_field_evidence(record: Mapping[str, Any]) -> bool:
    """Missing state is in the hot mapping, not an individual empty audit row."""
    if str(record.get('state') or 'unknown') not in {'missing', 'unknown'}:
        return True
    return any(record.get(key) not in (None, '', [], {}) for key in ('raw_value', 'normalized_value', 'evidence'))


def _normalization_mapping_hash(mapping: Mapping[str, Any], job: Mapping[str, Any]) -> str:
    projection = compact_catalog_payload({
        'unified_mapping': mapping,
        'description_text': job.get('description_text') or job.get('description') or '',
    }).get('unified_mapping', {})
    projection = _semantic_payload(projection)
    liveness = projection.get('timestamps', {}).get('last_seen_at')
    if isinstance(liveness, dict):
        liveness.pop('normalized_value', None)
    description = job.get('description_text') or job.get('description') or ''
    projection['canonical_description_sha256'] = hashlib.sha256(str(description).encode('utf-8')).hexdigest()
    for record in projection.get('company_urls', []):
        if isinstance(record, dict):
            record.pop('first_seen_at', None)
            record.pop('last_seen_at', None)
    return hashlib.sha256(_json(projection).encode('utf-8')).hexdigest()


def _assert_publication_size_is_safe(connection, *, previous_publication_id: str, next_count: int) -> None:
    if not previous_publication_id:
        return
    previous_count = int(
        connection.execute(
            "SELECT COUNT(*) AS count FROM acquisition_publication_jobs WHERE publication_id=?",
            (previous_publication_id,),
        ).fetchone()["count"]
        or 0
    )
    if previous_count < PUBLICATION_DROP_GUARD_MINIMUM:
        return
    minimum_count = max(1, ceil(previous_count * PUBLICATION_DROP_GUARD_RETENTION_RATIO))
    if next_count < minimum_count:
        raise CatastrophicPublicationDropError(
            "Publication size guard blocked head advance: "
            f"previous={previous_count}, next={next_count}, minimum={minimum_count}."
        )


class _BulkTraceConnection:
    """Emit safe statement timing without logging SQL values or parameters."""

    def __init__(self, connection: Any, batch_id: str):
        self._connection = connection
        self._batch_id = batch_id
        self._index = 0

    def _run(self, operation: str, sql: str, callback):
        self._index += 1
        index = self._index
        statement = " ".join(str(sql).strip().split()[:3]).upper()
        print(_json({
            "event": "bulk_statement_start",
            "batch_id": self._batch_id,
            "index": index,
            "operation": operation,
            "statement": statement,
        }), flush=True)
        started = monotonic()
        try:
            result = callback()
        except Exception as exc:
            print(_json({
                "event": "bulk_statement_error",
                "batch_id": self._batch_id,
                "index": index,
                "elapsed_seconds": round(monotonic() - started, 3),
                "error_type": type(exc).__name__,
                "error_message": str(exc)[:300],
            }), flush=True)
            raise
        print(_json({
            "event": "bulk_statement_complete",
            "batch_id": self._batch_id,
            "index": index,
            "elapsed_seconds": round(monotonic() - started, 3),
        }), flush=True)
        return result

    def execute(self, sql: str, parameters=()):
        return self._run(
            "execute", sql, lambda: self._connection.execute(sql, parameters)
        )

    def executemany(self, sql: str, parameter_rows):
        rows = list(parameter_rows)
        return self._run(
            "executemany", sql, lambda: self._connection.executemany(sql, rows)
        )

    def __getattr__(self, name: str):
        return getattr(self._connection, name)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _insert_publication_jobs_batched(
    connection,
    *,
    publication_id: str,
    canonical_job_ids: Iterable[str],
    batch_size: int = 5000,
) -> None:
    """Insert publication membership with bounded remote SQL round trips."""

    ids = [str(value) for value in canonical_job_ids if str(value).strip()]
    for offset in range(0, len(ids), max(1, int(batch_size))):
        batch = ids[offset : offset + max(1, int(batch_size))]
        connection.execute(
            "INSERT INTO acquisition_publication_jobs (publication_id, canonical_job_id) "
            "SELECT ?, CAST(value AS TEXT) FROM json_each(?)",
            (publication_id, _json(batch)),
        )


def _insert_publication_target_scope_batched(
    connection,
    *,
    scope_id: str,
    target_ids: Iterable[str],
    batch_size: int = 5000,
) -> None:
    ids = [str(value) for value in target_ids if str(value).strip()]
    for offset in range(0, len(ids), max(1, int(batch_size))):
        batch = ids[offset : offset + max(1, int(batch_size))]
        connection.execute(
            "INSERT OR IGNORE INTO acquisition_publication_target_scope (scope_id, target_id) "
            "SELECT ?, CAST(value AS TEXT) FROM json_each(?)",
            (scope_id, _json(batch)),
        )


def _update_publication_task_counts_batched(
    connection,
    *,
    publication_id: str,
    cycle_id: str,
    now: str,
    target_ids: Iterable[str] | None = None,
) -> None:
    selected = sorted({str(target_id) for target_id in target_ids or () if str(target_id)})
    if target_ids is not None and not selected:
        return
    target_filter = (
        "AND o.target_id IN (SELECT CAST(value AS TEXT) FROM json_each(?))"
        if target_ids is not None else ""
    )
    task_filter = (
        "AND target_id IN (SELECT CAST(value AS TEXT) FROM json_each(?))"
        if target_ids is not None else ""
    )
    selected_json = _json(selected) if target_ids is not None else ""
    connection.execute(
        f"""
        WITH published_counts AS (
            SELECT o.target_id, COUNT(DISTINCT pj.canonical_job_id) AS jobs_published
            FROM job_source_cycle_observations o
            JOIN acquisition_publication_jobs pj
              ON pj.canonical_job_id=o.canonical_job_id AND pj.publication_id=?
            WHERE o.cycle_id=? {target_filter}
            GROUP BY o.target_id
        )
        UPDATE acquisition_tasks
        SET jobs_published=COALESCE((
                SELECT published_counts.jobs_published
                FROM published_counts
                WHERE published_counts.target_id=acquisition_tasks.target_id
            ), 0),
            updated_at=?
        WHERE cycle_id=? {task_filter}
        """,
        (
            publication_id, cycle_id,
            *((selected_json,) if target_ids is not None else ()),
            now, cycle_id,
            *((selected_json,) if target_ids is not None else ()),
        ),
    )


def _decode(value: str | bytes | None, default: Any) -> Any:
    if value in (None, ""):
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def _dict_row(row) -> dict[str, Any]:
    return {key: row[key] for key in row.keys()}


def _json_row(row, fields: Iterable[str]) -> dict[str, Any]:
    item = _dict_row(row)
    for field in fields:
        key = str(field)
        if key in item:
            item[key[:-5] if key.endswith("_json") else key] = _decode(item.pop(key), {})
    return item


def _bool(value: Any) -> bool:
    return bool(int(value or 0))


def _observation_is_newer(candidate: str, previous: str) -> bool:
    """Return whether an observation may advance a durable projection.

    Source observations remain immutable evidence even when they arrive out of
    order.  Only a strictly newer timestamp may advance canonical/source-state
    projections; an equal timestamp is treated as a replay tie and therefore
    cannot regress the already accepted projection.
    """

    candidate_value = str(candidate or "").strip()
    previous_value = str(previous or "").strip()
    if not previous_value:
        return bool(candidate_value)
    if not candidate_value:
        return False
    try:
        candidate_dt = datetime.fromisoformat(candidate_value.replace("Z", "+00:00"))
        previous_dt = datetime.fromisoformat(previous_value.replace("Z", "+00:00"))
        if candidate_dt.tzinfo is None:
            candidate_dt = candidate_dt.replace(tzinfo=timezone.utc)
        if previous_dt.tzinfo is None:
            previous_dt = previous_dt.replace(tzinfo=timezone.utc)
        return candidate_dt > previous_dt
    except ValueError:
        # Legacy fixtures may contain non-ISO timestamps.  Their canonical
        # representation is still ordered deterministically as a fallback.
        return candidate_value > previous_value


def _publication_origin(value: str, *, default: str = "system") -> str:
    origin = str(value or default).strip().casefold()
    if origin not in PUBLICATION_ORIGINS:
        raise ValueError(
            f"Publication origin must be one of: {', '.join(sorted(PUBLICATION_ORIGINS))}."
        )
    return origin


def _snapshot_job_id(item: Mapping[str, Any]) -> str:
    return str(item.get("canonical_job_id") or item.get("job_id") or "").strip()


def _snapshot_comparison_key(item: Mapping[str, Any]) -> str:
    return _json(dict(item))


_PUBLICATION_PAYLOAD_FIELDS = (
    "listing_visibility",
    "employer_focus",
    "country",
    "application_destination",
    "easy_apply_status",
    "easyApply",
    "easy_apply",
    "workplace_arrangement",
    "workplace_type",
    "workplaceType",
    "remote_type",
    "seniority",
    "employment_type",
    "company_logo",
    "company_enrichment",
    "ownership_status",
    "company_match_status",
    "dedupe_state",
    "duplicate_state",
    "dedupe_status",
    "source_timestamps",
    "normalized_source_metadata",
    "source_posted_at",
    "posted_at",
    "posted_at_estimated",
    "date_posted",
    "published_at",
    "source_closed_at",
    "closed_at",
    "closedAt",
)
_PUBLICATION_PAYLOAD_MAPPINGS = frozenset(
    {"application_destination", "source_timestamps", "normalized_source_metadata", "employer_focus"}
)


def _publication_payload_sql(alias: str = 'v') -> str:
    fields=tuple(dict.fromkeys((*_PUBLICATION_PAYLOAD_FIELDS,'job_title','extraction_method','format',
        'source_provider','source_ats','source_platform','source_job_url','job_detail_url','apply_url_canonical','listing_visibility')))
    pairs=','.join(f"'{key}',json_extract({alias}.payload_json,'$.{key}')" for key in fields)
    return f"json_object({pairs},'source_raw_payload',json_object('format',json_extract({alias}.payload_json,'$.source_raw_payload.format')))"


def _compact_publication_candidate_rows(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Keep only validator inputs; raw producer payloads can be very large."""

    compacted: list[dict[str, Any]] = []
    for raw_row in rows:
        row = {str(key): raw_row[key] for key in raw_row.keys()}
        payload: dict[str, Any] = {}
        for field in _PUBLICATION_PAYLOAD_FIELDS:
            key = f"payload_{field}"
            value = row.pop(key, None)
            if value in (None, ""):
                continue
            if field in _PUBLICATION_PAYLOAD_MAPPINGS:
                value = _decode(value, {})
            payload[field] = value
        row["version_payload_json"] = _json(payload)
        compacted.append(row)
    return compacted


def _posting_anchor(job: Mapping[str, Any], observed_at: str) -> tuple[str, str, str]:
    """Return the immutable first-observation posting-age anchor."""

    timestamps = job.get("source_timestamps") if isinstance(job.get("source_timestamps"), Mapping) else {}
    fields = timestamps.get("fields") if isinstance(timestamps.get("fields"), Mapping) else {}
    posted = fields.get("source_posted_at") if isinstance(fields.get("source_posted_at"), Mapping) else {}
    value = str(posted.get("value") or "").strip()
    if value:
        state = str(posted.get("state") or "present").strip().casefold()
        if state == "inferred":
            return value, "source_posted_age", "relative_source_age"
        return value, "source_posted_at", "source_timestamp"
    return str(observed_at or ""), "first_seen_at", "capture_timestamp"


def _is_unknown_value(value: Any) -> bool:
    return isinstance(value, str) and value.strip().casefold() in {
        "unknown",
        "not available",
        "not disclosed",
        "undisclosed",
        "n/a",
    }


_COMPANY_PROFILE_FIELDS = (
    "description",
    "website",
    "careers_page",
    "industry",
    "company_size",
    "headquarters",
    "founded_year",
    "company_stage",
    "funding_stage",
    "total_funding",
    "funding_year",
    "leadership_type",
    "benefits",
    "sponsorship",
    "logo",
)


def _profile_field(value: Any = None, *, source: str = "", provenance_url: str = "", verified_at: str = "") -> dict[str, Any]:
    known = value not in (None, "", []) and not _is_unknown_value(value)
    return {
        "value": value if known else None,
        "state": "known" if known else "unknown",
        "provenance": {"source": str(source or ""), "url": str(provenance_url or "")} if known else None,
        "verified_at": str(verified_at or "") if known else None,
    }


def _company_profile_payload(source: Mapping[str, Any] | None, *, provenance_url: str, verified_at: str) -> dict[str, Any]:
    raw = dict(source or {})
    aliases = {
        "description": ("description", "company_description", "about"),
        "website": ("website", "company_website", "site"),
        "careers_page": ("careers_page", "careers_url", "career_page", "jobs_url"),
        "industry": ("industry", "company_industry"),
        "company_size": ("company_size", "size", "employees"),
        "headquarters": ("headquarters", "company_headquarters", "hq"),
        "founded_year": ("founded_year", "company_founded_year", "founded"),
        "company_stage": ("company_stage", "stage", "company_growth_stage"),
        "funding_stage": ("funding_stage", "company_funding_stage"),
        "total_funding": ("total_funding", "total_funding_amount", "funding"),
        "funding_year": ("funding_year", "last_funding_year"),
        "leadership_type": ("leadership_type", "leadership"),
        "benefits": ("benefits", "company_benefits"),
        "sponsorship": ("sponsorship", "sponsorship_information", "sponsors_h1b"),
        "logo": ("logo_url", "logo", "company_logo"),
    }
    return {
        "schema_version": "phase_f_v1",
        "fields": {
            field: _profile_field(
                next((raw.get(alias) for alias in names if raw.get(alias) not in (None, "", [])), None),
                source="official_employer_source" if raw else "",
                provenance_url=provenance_url,
                verified_at=verified_at,
            )
            for field, names in aliases.items()
        },
    }


def _profile_status_from_payload(profile: Mapping[str, Any] | None) -> str:
    fields = profile.get("fields") if isinstance(profile, Mapping) else {}
    if not isinstance(fields, Mapping) or not fields:
        return "absent"
    states = {str(value.get("state") or "unknown") for value in fields.values() if isinstance(value, Mapping)}
    if "conflicted" in states:
        return "conflicted"
    known = sum(
        1
        for value in fields.values()
        if isinstance(value, Mapping) and str(value.get("state") or "") == "known" and value.get("value") not in (None, "", [])
    )
    if known == 0:
        return "absent"
    return "present" if known == len(_COMPANY_PROFILE_FIELDS) else "incomplete"
class SqliteAcquisitionStore(_SqliteStore):
    """Durable repository for system-owned acquisition work and public catalog state."""

    @staticmethod
    def _assert_cycle_lease_connection(
        connection,
        *,
        cycle_id: str,
        lease_owner: str,
        lease_token: str,
        now: str | None = None,
    ) -> None:
        current = str(now or utc_now_iso())
        row = connection.execute(
            """
            SELECT status, lease_owner, lease_token, lease_expires_at
            FROM acquisition_cycles WHERE cycle_id=?
            """,
            (cycle_id,),
        ).fetchone()
        if row is None or not (
            str(row["status"] or "") == "running"
            and str(row["lease_owner"] or "") == str(lease_owner or "")
            and str(row["lease_token"] or "") == str(lease_token or "")
            and str(row["lease_expires_at"] or "") > current
        ):
            raise AcquisitionLeaseLostError(f"Acquisition cycle lease lost: {cycle_id}")

    @classmethod
    def _assert_task_lease_connection(
        cls,
        connection,
        *,
        task_id: str,
        lease_owner: str,
        lease_token: str,
        attempt_count: int | None = None,
        now: str | None = None,
    ) -> None:
        current = str(now or utc_now_iso())
        row = connection.execute(
            """
            SELECT status, lease_owner, lease_token, lease_expires_at, attempt_count
            FROM acquisition_tasks WHERE task_id=?
            """,
            (task_id,),
        ).fetchone()
        if row is None or not (
            str(row["status"] or "") == "running"
            and str(row["lease_owner"] or "") == str(lease_owner or "")
            and str(row["lease_token"] or "") == str(lease_token or "")
            and str(row["lease_expires_at"] or "") > current
            and (attempt_count is None or int(row["attempt_count"] or 0) == int(attempt_count))
        ):
            raise AcquisitionLeaseLostError(f"Acquisition task lease lost: {task_id}")

    def ensure_targets(self, targets: Iterable[Mapping[str, Any]]) -> None:
        now = utc_now_iso()
        rows = [dict(target) for target in targets]

        def write(connection) -> None:
            parameters = []
            for target in rows:
                target_id = str(target.get("target_id") or "").strip()
                if not target_id:
                    raise ValueError("Acquisition target requires target_id.")
                target_kind = str(target.get("target_kind") or "employer_career_site")
                is_quarantined = target_kind.casefold() == "fixture" or target_id in {"fixture_source", "x"}
                parameters.append(
                    (
                        target_id,
                        str(target.get("target_kind") or "employer_career_site"),
                        str(target.get("display_name") or target_id),
                        str(target.get("canonical_target_url") or ""),
                        str(target.get("provenance_url") or ""),
                        str(target.get("request_url") or target.get("canonical_target_url") or ""),
                        str(target.get("connector") or "bounded_probe"),
                        str(target.get("provider") or ""),
                        str(target.get("source_token") or ""),
                        str(target.get("policy_version") or "phase_a_v1"),
                        "quarantined" if is_quarantined else str(target.get("maturity_state") or "unproven"),
                        0 if is_quarantined else int(bool(target.get("enabled", False))),
                        0 if is_quarantined else int(bool(target.get("publication_enabled", False))),
                        max(1, int(target.get("max_direct_requests") or 3)),
                        str(target.get("request_mode") or "direct"),
                        _json(
                            {
                                **dict(target.get("config") or {}),
                                **(
                                    {"official_employer_hosts": list(target.get("official_employer_hosts") or [])}
                                    if target.get("official_employer_hosts")
                                    else {}
                                ),
                                **(
                                    {"canonical_company_name": str(target.get("canonical_company_name") or "")}
                                    if target.get("canonical_company_name")
                                    else {}
                                ),
                                **(
                                    {"canonical_company_id": str(target.get("canonical_company_id") or "")}
                                    if target.get("canonical_company_id")
                                    else {}
                                ),
                            }
                        ),
                        int(is_quarantined),
                        "fixture_or_test_target" if is_quarantined else "",
                        now if is_quarantined else "",
                        now,
                        now,
                    ),
                )
            if parameters:
                connection.executemany(
                    """
                    INSERT INTO acquisition_targets (
                        target_id, target_kind, display_name, canonical_target_url,
                        provenance_url, request_url, connector, provider, source_token,
                        policy_version, maturity_state, enabled, publication_enabled,
                        max_direct_requests, request_mode, config_json, quarantined,
                        quarantine_reason, quarantined_at, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(target_id) DO UPDATE SET
                        target_kind=excluded.target_kind,
                        display_name=excluded.display_name,
                        canonical_target_url=excluded.canonical_target_url,
                        provenance_url=excluded.provenance_url,
                        request_url=excluded.request_url,
                        connector=excluded.connector,
                        provider=excluded.provider,
                        source_token=excluded.source_token,
                        policy_version=excluded.policy_version,
                        maturity_state=CASE WHEN acquisition_targets.quarantined=1 THEN 'quarantined' ELSE excluded.maturity_state END,
                        enabled=CASE WHEN acquisition_targets.quarantined=1 THEN 0 ELSE excluded.enabled END,
                        publication_enabled=CASE WHEN acquisition_targets.quarantined=1 THEN 0 ELSE excluded.publication_enabled END,
                        max_direct_requests=excluded.max_direct_requests,
                        request_mode=excluded.request_mode,
                        config_json=excluded.config_json,
                        updated_at=excluded.updated_at
                    """,
                    parameters,
                )

        self._run_transaction(write)

    def list_target_ids(self) -> set[str]:
        """Return target identities without fetching large target payloads."""

        with self._connect() as connection:
            rows = connection.execute("SELECT target_id FROM acquisition_targets").fetchall()
        return {str(row["target_id"] or "").strip() for row in rows if str(row["target_id"] or "").strip()}

    def list_targets(self, *, include_disabled: bool = True) -> list[dict[str, Any]]:
        with self._connect() as connection:
            sql = "SELECT * FROM acquisition_targets"
            params: tuple[Any, ...] = ()
            if not include_disabled:
                sql += " WHERE enabled = 1 AND COALESCE(quarantined, 0) = 0"
            sql += " ORDER BY target_kind, display_name"
            rows = connection.execute(sql, params).fetchall()
        return [self._target_payload(_dict_row(row)) for row in rows]

    def get_target(self, target_id: str) -> dict[str, Any]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM acquisition_targets WHERE target_id = ?",
                (str(target_id or "").strip(),),
            ).fetchone()
        if row is None:
            raise KeyError(f"Acquisition target '{target_id}' not found.")
        return self._target_payload(_dict_row(row))

    def update_target_state(
        self,
        target_id: str,
        *,
        maturity_state: str,
        reason: str,
        zero_yield_streak: int | None = None,
        attempted_at: str = "",
        successful_at: str = "",
    ) -> None:
        now = utc_now_iso()
        with self._connect() as connection:
            current = connection.execute(
                "SELECT maturity_state, zero_yield_streak, last_success_at, last_state_transition_at "
                "FROM acquisition_targets WHERE target_id = ?",
                (target_id,),
            ).fetchone()
            if current is None:
                raise KeyError(f"Acquisition target '{target_id}' not found.")
            previous = str(current["maturity_state"] or "")
            streak = (
                int(current["zero_yield_streak"] or 0) if zero_yield_streak is None else max(0, int(zero_yield_streak))
            )
            preserved_success = str(current["last_success_at"] or "")
            connection.execute(
                """
                UPDATE acquisition_targets
                SET maturity_state = ?, zero_yield_streak = ?, last_attempt_at = ?,
                    last_success_at = ?, last_state_transition_at = ?,
                    state_transition_reason = ?, updated_at = ?
                WHERE target_id = ?
                """,
                (
                    str(maturity_state),
                    streak,
                    str(attempted_at or now),
                    str(successful_at or preserved_success),
                    now if previous != maturity_state else str(current["last_state_transition_at"] or ""),
                    str(reason or ""),
                    now,
                    target_id,
                ),
            )

    def claim_due_cycle(
        self,
        *,
        window_key: str,
        lease_owner: str,
        scheduled_at: str,
        lease_seconds: int = 300,
        force: bool = False,
        manifest_version: str = "",
        scope_key: str = "",
    ) -> dict[str, Any] | None:
        cycle_id = f"acq_cycle_{uuid4().hex}"
        now = utc_now_iso()
        lease_expires = utc_plus_seconds(lease_seconds)
        lease_token = uuid4().hex
        raw_scope = str(scope_key or "").strip()
        # Legacy repository callers intentionally use independent fixture
        # windows. The production scheduler supplies an explicit scope key;
        # only those explicit scopes participate in cross-window coalescing.
        normalized_scope = raw_scope or f"legacy:{window_key}"
        normalized_manifest = str(manifest_version or "").strip()

        def claim(connection):
            existing = connection.execute(
                "SELECT * FROM acquisition_cycles WHERE window_key = ?",
                (window_key,),
            ).fetchone()
            if existing is None:
                active = connection.execute(
                    """
                    SELECT * FROM acquisition_cycles
                    WHERE scope_key=? AND status IN ('running', 'partial', 'interrupted')
                    ORDER BY started_at DESC, cycle_id DESC LIMIT 1
                    """,
                    (normalized_scope,),
                ).fetchone()
                if active is not None and str(active["status"] or "") == "running" and str(active["lease_expires_at"] or "") > now:
                    return None
                if active is not None:
                    existing = active
                    connection.execute(
                        "UPDATE acquisition_cycles SET window_key=? WHERE cycle_id=?",
                        (window_key, str(active["cycle_id"])),
                    )
            if existing is not None:
                existing_payload = _dict_row(existing)
                status = str(existing_payload.get("status") or "")
                lease = str(existing_payload.get("lease_expires_at") or "")
                if status == "running" and lease > now:
                    return None
                if status == "completed" and not force:
                    return None
                if status == "recovery_required" and not force:
                    return None
                if status in {"partial", "interrupted"} and not force:
                    pending = connection.execute(
                        """
                        SELECT 1 FROM acquisition_tasks
                        WHERE cycle_id=? AND (
                            status IN ('pending', 'retry')
                            OR (status='running' AND lease_expires_at <= ?)
                        ) LIMIT 1
                        """,
                        (str(existing_payload["cycle_id"]), now),
                    ).fetchone()
                    if pending is None:
                        return None
                connection.execute(
                    """
                    UPDATE acquisition_cycles
                    SET status='running', lease_owner=?, lease_token=?, lease_expires_at=?,
                        manifest_version=?, scope_key=?, started_at=?, completed_at='',
                        error_code='', error_message='', updated_at=?
                    WHERE cycle_id = ?
                    """,
                    (
                        lease_owner,
                        lease_token,
                        lease_expires,
                        normalized_manifest,
                        normalized_scope,
                        now,
                        now,
                        existing_payload["cycle_id"],
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM acquisition_cycles WHERE cycle_id = ?",
                    (existing_payload["cycle_id"],),
                ).fetchone()
                return _dict_row(row)
            connection.execute(
                """
                INSERT INTO acquisition_cycles (
                    cycle_id, window_key, status, lease_owner, lease_token, lease_expires_at,
                    manifest_version, scope_key, scheduled_at, started_at, created_at, updated_at
                ) VALUES (?, ?, 'running', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cycle_id,
                    window_key,
                    lease_owner,
                    lease_token,
                    lease_expires,
                    normalized_manifest,
                    normalized_scope,
                    scheduled_at,
                    now,
                    now,
                    now,
                ),
            )
            row = connection.execute("SELECT * FROM acquisition_cycles WHERE cycle_id = ?", (cycle_id,)).fetchone()
            return _dict_row(row)

        return self._run_transaction(claim)

    def ensure_cycle_tasks(self, cycle_id: str, targets: Iterable[Mapping[str, Any]]) -> None:
        now = utc_now_iso()
        rows = [dict(target) for target in targets if bool(target.get("enabled", False))]
        with self._connect() as connection:
            existing = {
                str(row["target_id"] or "").strip()
                for row in connection.execute(
                    "SELECT target_id FROM acquisition_tasks WHERE cycle_id = ?",
                    (cycle_id,),
                ).fetchall()
            }
            parameters = [
                (f"acq_task_{uuid4().hex}", cycle_id, str(target["target_id"]), now, now)
                for target in rows
                if str(target["target_id"] or "").strip() not in existing
            ]
            if parameters:
                connection.executemany(
                    """
                    INSERT INTO acquisition_tasks (
                        task_id, cycle_id, target_id, status, created_at, updated_at
                    ) VALUES (?, ?, ?, 'pending', ?, ?)
                    ON CONFLICT(cycle_id, target_id) DO NOTHING
                    """,
                    parameters,
                )

    def set_cycle_forecast(self, cycle_id: str, *, requests: int, credits: int) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE acquisition_cycles SET forecast_requests=?, forecast_credits=?, updated_at=? WHERE cycle_id=?",
                (max(0, int(requests)), max(0, int(credits)), utc_now_iso(), cycle_id),
            )

    def claim_next_task(
        self,
        *,
        cycle_id: str,
        lease_owner: str,
        lease_seconds: int = 300,
        cycle_lease_token: str = "",
        max_attempts: int = 3,
    ) -> dict[str, Any] | None:
        now = utc_now_iso()
        lease_expires = utc_plus_seconds(lease_seconds)
        task_lease_token = uuid4().hex
        normalized_max_attempts = max(1, int(max_attempts))

        def claim(connection):
            if cycle_lease_token:
                self._assert_cycle_lease_connection(
                    connection,
                    cycle_id=cycle_id,
                    lease_owner=lease_owner,
                    lease_token=cycle_lease_token,
                    now=now,
                )
            row = connection.execute(
                """
                SELECT * FROM acquisition_tasks
                WHERE cycle_id = ? AND (
                    (status = 'pending' AND (next_attempt_at='' OR next_attempt_at <= ?))
                    OR (status = 'retry' AND (next_attempt_at='' OR next_attempt_at <= ?))
                    OR (status = 'running' AND lease_expires_at <= ?)
                ) AND attempt_count < CASE WHEN max_attempts > 0 THEN max_attempts ELSE ? END
                ORDER BY CASE target_id
                    WHEN 'n26_greenhouse' THEN 0
                    WHEN 'qonto_lever' THEN 1
                    ELSE 2
                END, created_at, target_id, task_id
                LIMIT 1
                """,
                (cycle_id, now, now, now, normalized_max_attempts),
            ).fetchone()
            if row is None:
                return None
            task_id = str(row["task_id"])
            connection.execute(
                """
                UPDATE acquisition_tasks
                SET status='running', attempt_count=attempt_count+1, max_attempts=?, lease_owner=?,
                    lease_token=?, lease_expires_at=?, started_at=?, completed_at='',
                    next_attempt_at='', updated_at=?
                WHERE task_id = ?
                """,
                (normalized_max_attempts, lease_owner, task_lease_token, lease_expires, now, now, task_id),
            )
            updated = connection.execute("SELECT * FROM acquisition_tasks WHERE task_id = ?", (task_id,)).fetchone()
            return _dict_row(updated)

        return self._run_transaction(claim)

    def heartbeat_cycle(
        self,
        cycle_id: str,
        *,
        lease_owner: str,
        lease_token: str,
        lease_seconds: int = 300,
    ) -> bool:
        now = utc_now_iso()
        lease_expires = utc_plus_seconds(lease_seconds)
        with self._connect() as connection:
            updated = connection.execute(
                """
                UPDATE acquisition_cycles
                SET lease_expires_at=?, updated_at=?
                WHERE cycle_id=? AND status='running' AND lease_owner=?
                  AND lease_token=? AND lease_expires_at > ?
                """,
                (lease_expires, now, cycle_id, lease_owner, lease_token, now),
            )
            return updated.rowcount == 1

    def heartbeat_task(
        self,
        task_id: str,
        *,
        lease_owner: str,
        lease_token: str,
        attempt_count: int,
        lease_seconds: int = 300,
    ) -> bool:
        now = utc_now_iso()
        lease_expires = utc_plus_seconds(lease_seconds)
        with self._connect() as connection:
            updated = connection.execute(
                """
                UPDATE acquisition_tasks
                SET lease_expires_at=?, updated_at=?
                WHERE task_id=? AND status='running' AND lease_owner=?
                  AND lease_token=? AND attempt_count=? AND lease_expires_at > ?
                """,
                (lease_expires, now, task_id, lease_owner, lease_token, int(attempt_count), now),
            )
            return updated.rowcount == 1

    def assert_task_lease(
        self,
        task_id: str,
        *,
        lease_owner: str,
        lease_token: str,
        attempt_count: int | None = None,
    ) -> None:
        with self._connect() as connection:
            self._assert_task_lease_connection(
                connection,
                task_id=task_id,
                lease_owner=lease_owner,
                lease_token=lease_token,
                attempt_count=attempt_count,
            )

    def release_task(
        self,
        task_id: str,
        *,
        lease_owner: str,
        lease_token: str,
        attempt_count: int,
        delay_seconds: int = 0,
        error_code: str = "",
        error_message: str = "",
    ) -> None:
        now = utc_now_iso()
        next_attempt_at = utc_plus_seconds(max(0, int(delay_seconds))) if delay_seconds else now
        with self._connect() as connection:
            self._assert_task_lease_connection(
                connection,
                task_id=task_id,
                lease_owner=lease_owner,
                lease_token=lease_token,
                attempt_count=attempt_count,
                now=now,
            )
            updated = connection.execute(
                """
                UPDATE acquisition_tasks
                SET status='pending', lease_owner='', lease_token='', lease_expires_at='',
                    completed_at='', next_attempt_at=?, error_code=?, error_message=?,
                    last_error_code=?, last_error_message=?, updated_at=?
                WHERE task_id=? AND status='running' AND lease_owner=?
                  AND lease_token=? AND attempt_count=?
                """,
                (
                    next_attempt_at,
                    str(error_code or ""),
                    str(error_message or "")[:500],
                    str(error_code or ""),
                    str(error_message or "")[:500],
                    now,
                    task_id,
                    lease_owner,
                    lease_token,
                    int(attempt_count),
                ),
            )
            if updated.rowcount != 1:
                raise AcquisitionLeaseLostError(f"Acquisition task lease lost: {task_id}")

    def retry_task(
        self,
        task_id: str,
        *,
        lease_owner: str,
        lease_token: str,
        attempt_count: int,
        error_code: str,
        error_message: str = "",
        max_backoff_seconds: int = 3600,
    ) -> dict[str, Any]:
        """Checkpoint a transient failure with bounded deterministic backoff."""

        now = utc_now_iso()
        attempt = max(1, int(attempt_count))
        base_delay = min(max(1, int(max_backoff_seconds)), 30 * (2 ** max(0, attempt - 1)))
        jitter = int(hashlib.sha256(f"{task_id}:{attempt}".encode("utf-8")).hexdigest()[:2], 16) % 10
        with self._connect() as connection:
            self._assert_task_lease_connection(
                connection,
                task_id=task_id,
                lease_owner=lease_owner,
                lease_token=lease_token,
                attempt_count=attempt,
                now=now,
            )
            row = connection.execute(
                "SELECT max_attempts FROM acquisition_tasks WHERE task_id=?", (task_id,)
            ).fetchone()
            max_attempts = max(1, int(row["max_attempts"] or 3)) if row is not None else 3
            terminal = attempt >= max_attempts
            status = "failed" if terminal else "retry"
            next_attempt_at = "" if terminal else utc_plus_seconds(min(int(max_backoff_seconds), base_delay + jitter))
            updated = connection.execute(
                """
                UPDATE acquisition_tasks
                SET status=?, lease_owner='', lease_token='', lease_expires_at='',
                    completed_at=CASE WHEN ? THEN ? ELSE '' END,
                    next_attempt_at=?, error_code=?, error_message=?,
                    last_error_code=?, last_error_message=?, updated_at=?
                WHERE task_id=? AND status='running' AND lease_owner=?
                  AND lease_token=? AND attempt_count=?
                """,
                (
                    status,
                    int(terminal),
                    now,
                    next_attempt_at,
                    str(error_code or "")[:120],
                    str(error_message or "")[:500],
                    str(error_code or "")[:120],
                    str(error_message or "")[:500],
                    now,
                    task_id,
                    lease_owner,
                    lease_token,
                    attempt,
                ),
            )
            if updated.rowcount != 1:
                raise AcquisitionLeaseLostError(f"Acquisition task lease lost: {task_id}")
            result = connection.execute("SELECT * FROM acquisition_tasks WHERE task_id=?", (task_id,)).fetchone()
            return _dict_row(result)

    def reserve_request(
        self,
        *,
        cycle_id: str,
        task_id: str,
        target_id: str,
        request_url: str,
        method: str = "GET",
        mode: str = "direct",
        request_kind: str = "listing",
        idempotency_key: str,
        credits_estimated: int = 0,
        request_limit: int = 0,
        credit_limit: int = 0,
        task_lease_owner: str = "",
        task_lease_token: str = "",
        task_attempt_count: int | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()

        def reserve(connection):
            if task_lease_token:
                self._assert_task_lease_connection(
                    connection,
                    task_id=task_id,
                    lease_owner=task_lease_owner,
                    lease_token=task_lease_token,
                    attempt_count=task_attempt_count,
                    now=now,
                )
            existing = connection.execute(
                "SELECT * FROM acquisition_requests WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if existing is not None:
                return _dict_row(existing)
            request_id = f"acq_request_{uuid4().hex}"
            connection.execute(
                """
                INSERT INTO acquisition_requests (
                    request_id, idempotency_key, cycle_id, task_id, target_id,
                    request_url, method, mode, request_kind, status,
                    credits_estimated, started_at, dispatch_started_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'dispatching', ?, ?, '')
                """,
                (
                    request_id,
                    idempotency_key,
                    cycle_id,
                    task_id,
                    target_id,
                    request_url,
                    method,
                    mode,
                    request_kind,
                    max(0, int(credits_estimated)),
                    now,
                ),
            )
            connection.execute(
                """
                INSERT INTO acquisition_budget_reservations (
                    reservation_id, idempotency_key, cycle_id, task_id, target_id,
                    request_limit, credit_limit, requests_reserved, credits_reserved,
                    status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, 'reserved', ?)
                """,
                (
                    f"acq_reservation_{uuid4().hex}",
                    idempotency_key,
                    cycle_id,
                    task_id,
                    target_id,
                    max(0, int(request_limit)),
                    max(0, int(credit_limit)),
                    max(0, int(credits_estimated)),
                    now,
                ),
            )
            connection.execute(
                """
                UPDATE acquisition_cycles
                SET reserved_requests=reserved_requests+1,
                    reserved_credits=reserved_credits+?, updated_at=?
                WHERE cycle_id = ?
                """,
                (max(0, int(credits_estimated)), now, cycle_id),
            )
            row = connection.execute(
                "SELECT * FROM acquisition_requests WHERE request_id = ?", (request_id,)
            ).fetchone()
            return _dict_row(row)

        return self._run_transaction(reserve)

    def mark_request_dispatching(
        self,
        request_id: str,
        *,
        task_lease_owner: str = "",
        task_lease_token: str = "",
        task_attempt_count: int | None = None,
    ) -> None:
        """Durably mark the exact point at which the external call is about to start."""

        now = utc_now_iso()
        with self._connect() as connection:
            if task_lease_token:
                row = connection.execute(
                    "SELECT task_id FROM acquisition_requests WHERE request_id=?", (request_id,)
                ).fetchone()
                if row is None:
                    raise KeyError(f"Acquisition request '{request_id}' not found.")
                self._assert_task_lease_connection(
                    connection,
                    task_id=str(row["task_id"]),
                    lease_owner=task_lease_owner,
                    lease_token=task_lease_token,
                    attempt_count=task_attempt_count,
                    now=now,
                )
            updated = connection.execute(
                """
                UPDATE acquisition_requests
                SET status='dispatching', dispatch_started_at=?
                WHERE request_id=? AND completed_at=''
                """,
                (now, request_id),
            )
            if updated.rowcount != 1:
                raise KeyError(f"Acquisition request '{request_id}' is not dispatchable.")

    def complete_request(
        self,
        request_id: str,
        *,
        status: str,
        provider_status: int = 0,
        credits_actual: int = 0,
        jobs_returned: int = 0,
        resolved_url: str = "",
        latency_ms: int = 0,
        detail: Mapping[str, Any] | None = None,
        error_code: str = "",
        error_message: str = "",
        recovery_state: str = "",
        uncertain_external_outcome: bool = False,
        task_lease_owner: str = "",
        task_lease_token: str = "",
        task_attempt_count: int | None = None,
    ) -> None:
        now = utc_now_iso()

        def complete(connection):
            row = connection.execute(
                "SELECT * FROM acquisition_requests WHERE request_id = ?", (request_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Acquisition request '{request_id}' not found.")
            if task_lease_token:
                self._assert_task_lease_connection(
                    connection,
                    task_id=str(row["task_id"]),
                    lease_owner=task_lease_owner,
                    lease_token=task_lease_token,
                    attempt_count=task_attempt_count,
                    now=now,
                )
            if str(row["completed_at"] or ""):
                return
            actual = max(0, int(credits_actual))
            connection.execute(
                """
                UPDATE acquisition_requests
                SET status=?, provider_status=?, credits_actual=?, jobs_returned=?,
                    resolved_url=?, latency_ms=?, detail_json=?, completed_at=?, error_code=?, error_message=?,
                    recovery_state=?, uncertain_external_outcome=?
                WHERE request_id = ?
                """,
                (
                    status,
                    int(provider_status or 0),
                    actual,
                    max(0, int(jobs_returned)),
                    str(resolved_url or ""),
                    max(0, int(latency_ms or 0)),
                    _json(dict(detail or {})),
                    now,
                    error_code,
                    error_message,
                    recovery_state,
                    int(bool(uncertain_external_outcome)),
                    request_id,
                ),
            )
            reservation_status = {
                "completed": "reconciled",
                "uncertain": "uncertain",
                "blocked": "blocked",
            }.get(str(status), "failed")
            reconciled_at = "" if reservation_status == "uncertain" else now
            connection.execute(
                """
                UPDATE acquisition_budget_reservations
                SET requests_actual=1, credits_actual=?, status=?, reconciled_at=?
                WHERE idempotency_key = ?
                """,
                (actual, reservation_status, reconciled_at, str(row["idempotency_key"])),
            )
            connection.execute(
                """
                UPDATE acquisition_cycles
                SET actual_requests=actual_requests+1, actual_credits=actual_credits+?, updated_at=?
                WHERE cycle_id = ?
                """,
                (actual, now, str(row["cycle_id"])),
            )

        self._run_transaction(complete)

    def record_job_rejections(
        self,
        *,
        request_id: str,
        cycle_id: str,
        task_id: str,
        target_id: str,
        rejections: Iterable[Mapping[str, Any]],
        observed_at: str = "",
        lease_owner: str = "",
        lease_token: str = "",
        attempt_count: int | None = None,
    ) -> None:
        """Persist every source record rejected before canonical ingestion."""

        now = str(observed_at or utc_now_iso())
        rows = [dict(item) for item in rejections]
        if not rows:
            return
        with self._connect() as connection:
            if lease_token:
                self._assert_task_lease_connection(
                    connection,
                    task_id=task_id,
                    lease_owner=lease_owner,
                    lease_token=lease_token,
                    attempt_count=attempt_count,
                )
            connection.executemany(
                """
                INSERT OR IGNORE INTO acquisition_job_rejections (
                    rejection_id, request_id, cycle_id, task_id, target_id,
                    external_job_id, title, reason_code, observed_at, detail_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        f"acq_rejection_{uuid4().hex}",
                        request_id,
                        cycle_id,
                        task_id,
                        target_id,
                        str(item.get("external_job_id") or ""),
                        str(item.get("title") or ""),
                        str(item.get("reason") or "unknown_rejection"),
                        now,
                        _json(item),
                    )
                    for item in rows
                ],
            )

    def recover_dispatching_requests(self) -> list[dict[str, Any]]:
        """Convert abandoned pre-dispatch rows into explicit uncertain outcomes."""

        now = utc_now_iso()

        def recover(connection):
            rows = connection.execute(
                """
                SELECT * FROM acquisition_requests
                WHERE status IN ('dispatching', 'sent') AND completed_at=''
                ORDER BY started_at, request_id
                """
            ).fetchall()
            recovered: list[dict[str, Any]] = []
            for row in rows:
                payload = _dict_row(row)
                request_id = str(payload["request_id"])
                cycle_id = str(payload["cycle_id"])
                task_id = str(payload["task_id"])
                connection.execute(
                    """
                    UPDATE acquisition_requests
                    SET status='uncertain', completed_at=?, recovery_state='recovery_required',
                        uncertain_external_outcome=1, error_code='uncertain_external_outcome',
                        error_message='Worker stopped after durable dispatch state; external outcome is unknown.'
                    WHERE request_id=? AND completed_at=''
                    """,
                    (now, request_id),
                )
                connection.execute(
                    """
                    UPDATE acquisition_budget_reservations
                    SET requests_actual=1, status='uncertain', reconciled_at=''
                    WHERE idempotency_key=?
                    """,
                    (str(payload["idempotency_key"]),),
                )
                connection.execute(
                    """
                    UPDATE acquisition_cycles
                    SET status='recovery_required', actual_requests=actual_requests+1,
                        lease_owner='', lease_expires_at='', completed_at=?,
                        error_code='uncertain_external_outcome',
                        error_message='One or more acquisition requests require explicit recovery.', updated_at=?
                    WHERE cycle_id=?
                    """,
                    (now, now, cycle_id),
                )
                connection.execute(
                    """
                    UPDATE acquisition_tasks
                    SET status='recovery_required', completed_at=?, lease_owner='', lease_expires_at='',
                        error_code='uncertain_external_outcome',
                        error_message='External acquisition may have occurred; explicit recovery is required.', updated_at=?
                    WHERE task_id=?
                    """,
                    (now, now, task_id),
                )
                updated = connection.execute(
                    "SELECT * FROM acquisition_requests WHERE request_id=?", (request_id,)
                ).fetchone()
                recovered.append(self._request_payload(_dict_row(updated)))
            return recovered

        return self._run_transaction(recover)

    def decide_uncertain_request(
        self,
        request_id: str,
        *,
        decision: str,
        reason: str = "",
    ) -> dict[str, Any]:
        """Release an uncertain reservation or explicitly authorize one bounded retry."""

        normalized = str(decision or "").strip().casefold()
        if normalized not in {"release", "retry"}:
            raise ValueError("Uncertain request decision must be 'release' or 'retry'.")
        if normalized == "release" and not str(reason or "").strip():
            raise ValueError("A release decision requires an audit reason.")
        now = utc_now_iso()

        def decide(connection):
            row = connection.execute(
                "SELECT * FROM acquisition_requests WHERE request_id=? AND status='uncertain'",
                (request_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Uncertain acquisition request '{request_id}' not found.")
            payload = _dict_row(row)
            cycle_id = str(payload["cycle_id"])
            task_id = str(payload["task_id"])
            target_id = str(payload["target_id"])
            if normalized == "release":
                connection.execute(
                    """
                    UPDATE acquisition_requests
                    SET status='reconciled_unknown', recovery_state='released_without_retry',
                        error_code='released_without_retry', error_message=?
                    WHERE request_id=?
                    """,
                    (str(reason)[:500], request_id),
                )
                connection.execute(
                    """
                    UPDATE acquisition_budget_reservations
                    SET status='released', reconciled_at=?
                    WHERE idempotency_key=?
                    """,
                    (now, str(payload["idempotency_key"])),
                )
                connection.execute(
                    """
                    UPDATE acquisition_tasks
                    SET status='reconciled_unknown', error_code='released_without_retry',
                        error_message=?, updated_at=? WHERE task_id=?
                    """,
                    (str(reason)[:500], now, task_id),
                )
                unresolved = connection.execute(
                    "SELECT COUNT(*) AS count FROM acquisition_requests WHERE cycle_id=? AND status='uncertain'",
                    (cycle_id,),
                ).fetchone()["count"]
                if int(unresolved or 0) == 0:
                    connection.execute(
                        """
                        UPDATE acquisition_cycles
                        SET status='partial', lease_owner='', lease_expires_at='', completed_at=?,
                            error_code='uncertain_request_released', error_message=?, updated_at=?
                        WHERE cycle_id=?
                        """,
                        (now, str(reason)[:500], now, cycle_id),
                    )
            else:
                target = connection.execute(
                    "SELECT max_direct_requests FROM acquisition_targets WHERE target_id=?", (target_id,)
                ).fetchone()
                limit = max(1, int(target["max_direct_requests"] or 1)) if target is not None else 1
                prior = connection.execute(
                    """
                    SELECT COUNT(*) AS count FROM acquisition_requests
                    WHERE cycle_id=? AND target_id=? AND status NOT IN ('reconciled_unknown', 'released')
                    """,
                    (cycle_id, target_id),
                ).fetchone()["count"]
                if int(prior or 0) >= limit:
                    raise RuntimeError("Explicit retry would exceed the target request ceiling.")
                connection.execute(
                    """
                    UPDATE acquisition_requests
                    SET status='retry_authorized', recovery_state='retry_authorized',
                        error_code='retry_authorized', error_message=?
                    WHERE request_id=?
                    """,
                    (str(reason or "Explicit bounded retry authorized")[:500], request_id),
                )
                connection.execute(
                    """
                    UPDATE acquisition_budget_reservations
                    SET status='retry_authorized'
                    WHERE idempotency_key=?
                    """,
                    (str(payload["idempotency_key"]),),
                )
                connection.execute(
                    """
                    UPDATE acquisition_tasks
                    SET status='pending', completed_at='', lease_owner='', lease_expires_at='',
                        error_code='retry_authorized', error_message=?, updated_at=? WHERE task_id=?
                    """,
                    (str(reason or "Explicit bounded retry authorized")[:500], now, task_id),
                )
                connection.execute(
                    """
                    UPDATE acquisition_cycles
                    SET status='running', lease_owner='', lease_expires_at='', completed_at='',
                        error_code='', error_message='', updated_at=? WHERE cycle_id=?
                    """,
                    (now, cycle_id),
                )
            updated = connection.execute(
                "SELECT * FROM acquisition_requests WHERE request_id=?", (request_id,)
            ).fetchone()
            return self._request_payload(_dict_row(updated))

        return self._run_transaction(decide)

    def _stage_producer_ingest_batch(
        self,
        connection,
        snapshots: Iterable[Mapping[str, Any]],
        *,
        batch_id: str,
    ) -> dict[str, Any]:
        """Normalize and resolve a bounded producer batch with set-based reads.

        This method intentionally does no final projection yet.  It is the
        first half of the bulk transaction: one target read, bounded
        ``executemany`` staging loads, then set-based replay and canonical-job
        resolution.  The caller must project and delete the batch in the same
        transaction.
        """

        snapshot_rows = [dict(item) for item in snapshots]
        if not snapshot_rows:
            raise ValueError("A producer ingest batch must contain at least one snapshot.")
        if len(snapshot_rows) > 50:
            raise ValueError("A producer ingest batch may contain at most 50 companies.")
        target_ids = [str(item.get("target_id") or "").strip() for item in snapshot_rows]
        if any(not value for value in target_ids) or len(target_ids) != len(set(target_ids)):
            raise ValueError("Producer ingest batch target IDs must be non-empty and unique.")
        placeholders = ",".join("?" for _ in target_ids)
        targets = {
            str(row["target_id"]): _dict_row(row)
            for row in connection.execute(
                f"SELECT * FROM acquisition_targets WHERE target_id IN ({placeholders})",
                tuple(target_ids),
            ).fetchall()
        }
        missing_targets = sorted(set(target_ids) - set(targets))
        if missing_targets:
            raise KeyError(f"Acquisition targets not found: {', '.join(missing_targets)}")

        now = utc_now_iso()
        staged: list[tuple[Any, ...]] = []
        archive_inputs: list[tuple[Mapping[str, Any], Mapping[str, Any], Mapping[str, Any] | None]] = []
        staged_targets: list[tuple[Any, ...]] = []
        snapshot_ids: list[tuple[str, str, str]] = []
        seen: set[tuple[str, str]] = set()
        seen_external_ids: set[tuple[str, str]] = set()
        row_number = 0
        cycle_ids: set[str] = set()
        for snapshot in snapshot_rows:
            target_id = str(snapshot["target_id"])
            target = targets[target_id]
            cycle_id = str(snapshot.get("cycle_id") or "").strip()
            task_id = str(snapshot.get("task_id") or "").strip()
            if not cycle_id or not task_id:
                raise ValueError("Bulk snapshots require cycle_id and task_id.")
            cycle_ids.add(cycle_id)
            observed_at = str(snapshot.get("observed_at") or now)
            config = _decode(target.get("config_json"), {})
            company_name = (
                canonical_employer_name({**self._target_payload(dict(target)), "target_id": target_id})
                or source_employer_name(str(target.get("display_name") or ""))
                or target_id
            )
            company_id = str(config.get("canonical_company_id") or f"canonical_company_{uuid4().hex}")
            grace_attempts = max(1, int(config.get("absence_grace_attempts") or 3))
            complete_snapshot = bool(snapshot.get("complete_snapshot"))
            valid_snapshot = bool(snapshot.get("valid_snapshot"))
            closure_safe = bool(
                snapshot.get("closure_safe") is True and snapshot.get("complete_snapshot") is True
                and snapshot.get("valid_snapshot") is True
            )
            supplied_snapshot_ids = snapshot.get("snapshot_external_ids")
            jobs = [dict(job) for job in snapshot.get("jobs") or ()]
            rejected_count = 0
            duplicate_count = 0
            external_values = (
                supplied_snapshot_ids
                if supplied_snapshot_ids is not None
                else (
                    job.get("job_id") or job.get("external_job_id") or job.get("id") or ""
                    for job in jobs
                )
            )
            snapshot_ids.extend(
                (batch_id, target_id, str(value).strip())
                for value in external_values
                if str(value).strip()
            )
            target_payload = {**self._target_payload(dict(target)), "target_id": target_id}
            for raw_job in jobs:
                job = normalize_job_for_ingestion(
                    raw_job,
                    {**target_payload, "canonical_company_name": company_name},
                    observed_at=observed_at,
                )
                title = str(job.get("title") or "").strip()
                original_url = canonicalize_url(
                    str(
                        job.get("job_detail_url")
                        or job.get("url")
                        or job.get("link")
                        or job.get("source_url")
                        or job.get("absolute_url")
                        or ""
                    ).strip()
                )
                if not title or not original_url:
                    rejected_count += 1
                    continue
                source_external_id = str(job.get("job_id") or job.get("external_job_id") or "").strip()
                external_id = source_external_id or original_url
                dedupe_key = (target_id, original_url)
                external_dedupe_key = (target_id, external_id)
                if dedupe_key in seen or external_dedupe_key in seen_external_ids:
                    duplicate_count += 1
                    continue
                seen.add(dedupe_key)
                seen_external_ids.add(external_dedupe_key)
                location_value = job.get("location") or job.get("location_raw") or ""
                if isinstance(location_value, Mapping):
                    location_value = location_value.get("name") or location_value.get("address") or ""
                location = str(location_value).strip()
                application_url = canonicalize_url(str(job.get("application_url") or ""))
                requisition_id = " ".join(
                    str(job.get("requisition_id") or job.get("requisitionId") or job.get("reference") or "")
                    .casefold()
                    .split()
                )
                job["external_id_source"] = "source_field" if source_external_id else "job_url_fallback"
                payload_hash = self._payload_hash(job)
                reusable = None  # Bulk reuse is resolved by one query below.
                archive_inputs.append((job, raw_job, reusable))
                row_number += 1
                staged.append(
                    (
                        batch_id,
                        row_number,
                        cycle_id,
                        task_id,
                        target_id,
                        company_id,
                        company_name,
                        external_id,
                        original_url,
                        application_url,
                        requisition_id,
                        self._identity_key(company_name, title, location, original_url),
                        self._identity_signature(company_name, title, location),
                        f"canonical_job_{uuid4().hex}",
                        reusable['observation_id'] if reusable else f"observation_{uuid4().hex}",
                        f"version_{uuid4().hex}",
                        title,
                        location,
                        str(job.get("description_text") or job.get("description") or job.get("full_description") or ""),
                        payload_hash,
                        hashlib.sha256(_json(raw_job).encode("utf-8")).hexdigest(),
                        observed_at,
                        None,
                        None,
                        _json(list(job.get("quality_warnings") or [])),
                        _json(job.get("unified_mapping") if isinstance(job.get("unified_mapping"), Mapping) else {}),
                        _normalization_mapping_hash(job.get('unified_mapping') or {}, job),
                        str(job.get("unified_rule_version") or UNIFIED_RULE_VERSION),
                        grace_attempts,
                    )
                )
            staged_targets.append(
                (
                    batch_id,
                    target_id,
                    task_id,
                    int(complete_snapshot),
                    int(valid_snapshot),
                    int(closure_safe),
                    observed_at,
                    str(snapshot.get("source") or ""),
                    len(jobs),
                    rejected_count,
                    duplicate_count,
                    max(0, int(snapshot.get("unresolved_observations") or 0)),
                )
            )
        if len(cycle_ids) != 1:
            raise ValueError("All snapshots in a producer ingest batch must belong to one cycle.")
        # Bound archive concurrency and pending work. Verify every source copy
        # before issuing the first staging write.
        if staged:
            requests = _json([[row[4],row[7],row[19],row[1]] for row in staged])
            reused = connection.execute('''WITH requested AS (
                SELECT json_extract(value,'$[0]') AS target_id,
                       json_extract(value,'$[1]') AS external_id,
                       json_extract(value,'$[2]') AS content_hash,
                       json_extract(value,'$[3]') AS row_number FROM json_each(?))
                SELECT r.row_number,o.observation_id,o.payload_json,o.raw_payload_json
                FROM requested r JOIN job_source_observations o ON o.observation_id=(
                    SELECT prior.observation_id FROM job_source_observations prior
                    JOIN canonical_jobs j ON j.canonical_job_id=prior.canonical_job_id
                    JOIN job_posting_versions v ON v.version_id=j.current_version_id
                    LEFT JOIN acquisition_version_quality q ON q.version_id=v.version_id
                    WHERE prior.target_id=r.target_id AND prior.external_job_id=r.external_id
                      AND prior.content_hash=r.content_hash
                      AND COALESCE(NULLIF(q.stable_content_hash,''),v.content_hash)=r.content_hash
                    ORDER BY prior.observed_at DESC LIMIT 1)''',(requests,)).fetchall()
            by_number={row['row_number']:dict(row) for row in reused
                       if _decode(row['payload_json'],{}).get('storage_evidence_key')}
            for index,row in enumerate(staged):
                reusable=by_number.get(row[1])
                if reusable:
                    staged[index]=row[:14]+(reusable['observation_id'],)+row[15:]
                    archive_inputs[index]=(*archive_inputs[index][:2],reusable)
        with ThreadPoolExecutor(max_workers=4) as executor:
            evidence_storage = create_catalog_evidence_storage() if archive_inputs else None
            for start in range(0, len(archive_inputs), 64):
                def preserve(pair):
                    job, raw_job, reusable = pair
                    if reusable:
                        return _decode(reusable['payload_json'], {}), _decode(reusable['raw_payload_json'], {})
                    return _catalog_storage_payloads(job, raw_job, storage=evidence_storage)
                results = executor.map(preserve, archive_inputs[start:start + 64])
                for index, (durable_payload, raw_reference) in enumerate(results, start):
                    row = staged[index]
                    staged[index] = row[:22] + (_json(durable_payload), _json(raw_reference)) + row[24:]
        connection.execute(
            "INSERT INTO acquisition_ingest_batches "
            "(batch_id, cycle_id, status, company_count, job_count, created_at) "
            "VALUES (?, ?, 'staging', ?, ?, ?)",
            (batch_id, next(iter(cycle_ids)), len(snapshot_rows), len(staged), now),
        )
        connection.executemany(
            "INSERT INTO acquisition_ingest_targets "
            "(batch_id, target_id, task_id, complete_snapshot, valid_snapshot, closure_safe, observed_at, "
            "source, received_count, rejected_count, duplicate_count, unresolved_count) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            staged_targets,
        )
        if snapshot_ids:
            connection.executemany(
                "INSERT OR IGNORE INTO acquisition_ingest_snapshot_ids "
                "(batch_id, target_id, external_job_id) VALUES (?, ?, ?)",
                snapshot_ids,
            )
        if staged:
            connection.executemany(
                """
                INSERT INTO acquisition_ingest_staging (
                    batch_id, row_number, cycle_id, task_id, target_id, company_id,
                    company_name, external_job_id, original_url, application_url,
                    requisition_id, identity_key, identity_signature, canonical_job_id,
                    observation_id, version_id, title, location, description, content_hash,
                    raw_content_hash, observed_at, payload_json, raw_payload_json,
                    quality_warnings_json, unified_mapping_json, unified_mapping_hash,
                    rule_version, grace_attempts
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                staged,
            )
            connection.execute(
                """
                UPDATE acquisition_ingest_staging AS s
                SET projection_action='replay'
                WHERE s.batch_id=? AND EXISTS (
                    SELECT 1 FROM job_source_cycle_observations o
                    WHERE o.target_id=s.target_id AND o.cycle_id=s.cycle_id
                      AND (o.external_job_id=s.external_job_id OR o.original_url=s.original_url)
                )
                """,
                (batch_id,),
            )
            connection.execute(
                """
                UPDATE acquisition_ingest_staging AS s
                SET resolved_canonical_job_id=COALESCE(
                    (SELECT j.canonical_job_id FROM canonical_jobs j WHERE j.identity_key=s.identity_key LIMIT 1),
                    (SELECT j.canonical_job_id FROM canonical_jobs j
                     WHERE j.identity_signature=s.identity_signature
                       AND j.lifecycle_state IN ('active','stale','reposted')
                       AND (EXISTS (SELECT 1 FROM job_source_observations o
                                    WHERE o.canonical_job_id=j.canonical_job_id
                                      AND s.application_url!=''
                                      AND COALESCE(NULLIF(o.application_url,''),NULLIF(o.apply_url,''))=s.application_url)
                            OR EXISTS (SELECT 1 FROM job_source_observations o
                                       WHERE o.canonical_job_id=j.canonical_job_id
                                         AND s.requisition_id!=''
                                         AND lower(COALESCE(json_extract(o.payload_json,'$.requisition_id'),
                                             json_extract(o.payload_json,'$.requisitionId'),
                                             json_extract(o.payload_json,'$.reference'),''))=s.requisition_id))
                     ORDER BY CASE j.lifecycle_state WHEN 'active' THEN 0 WHEN 'stale' THEN 1 ELSE 2 END,
                              j.first_seen_at, j.canonical_job_id LIMIT 1),
                    (SELECT j.canonical_job_id FROM canonical_jobs j WHERE j.canonical_url=s.original_url
                     ORDER BY j.first_seen_at, j.canonical_job_id LIMIT 1),
                    (SELECT a.canonical_job_id FROM canonical_job_url_aliases a WHERE a.url=s.original_url
                     ORDER BY a.created_at DESC LIMIT 1),
                    ''
                )
                WHERE s.batch_id=? AND s.projection_action!='replay'
                """,
                (batch_id,),
            )
            connection.execute(
                """
                UPDATE acquisition_ingest_staging AS s
                SET resolved_canonical_job_id=COALESCE(NULLIF(s.resolved_canonical_job_id,''),
                    (SELECT first.canonical_job_id FROM acquisition_ingest_staging first
                     WHERE first.batch_id=s.batch_id AND first.identity_key=s.identity_key
                     ORDER BY first.row_number LIMIT 1)),
                    projection_action=CASE
                        WHEN s.projection_action='replay' THEN 'replay'
                        WHEN s.resolved_canonical_job_id='' THEN 'new'
                        WHEN EXISTS (
                            SELECT 1 FROM job_posting_versions v
                            LEFT JOIN acquisition_version_quality q ON q.version_id=v.version_id
                            WHERE v.canonical_job_id=s.resolved_canonical_job_id
                              AND COALESCE(NULLIF(q.stable_content_hash,''),v.content_hash)=s.content_hash
                        ) AND s.observed_at > COALESCE((SELECT j.last_verified_at FROM canonical_jobs j
                             WHERE j.canonical_job_id=s.resolved_canonical_job_id),'') THEN 'unchanged'
                        WHEN s.observed_at > COALESCE((SELECT j.last_verified_at FROM canonical_jobs j
                             WHERE j.canonical_job_id=s.resolved_canonical_job_id),'') THEN 'update'
                        ELSE 'stale'
                    END
                WHERE s.batch_id=?
                """,
                (batch_id,),
            )
        summary = connection.execute(
            "SELECT projection_action, COUNT(*) AS count FROM acquisition_ingest_staging "
            "WHERE batch_id=? GROUP BY projection_action",
            (batch_id,),
        ).fetchall()
        return {
            "batch_id": batch_id,
            "companies": len(snapshot_rows),
            "jobs": len(staged),
            "actions": {str(row["projection_action"]): int(row["count"]) for row in summary},
        }

    def _project_producer_ingest_batch(self, connection, *, batch_id: str) -> dict[str, Any]:
        """Project one prepared batch with a bounded number of SQL statements."""

        now = utc_now_iso()
        # Reuse an already-linked target identity or exact canonical company
        # before creating anything.  This is the set-based equivalent of
        # _ensure_company and prevents aliases from producing duplicates.
        connection.execute(
            """
            UPDATE acquisition_ingest_staging AS s
            SET company_id=COALESCE(
                (SELECT k.company_id FROM company_identity_keys k
                 WHERE k.identity_key='target:' || s.target_id LIMIT 1),
                (SELECT c.company_id FROM canonical_companies c
                 WHERE c.company_id=s.company_id LIMIT 1),
                (SELECT c.company_id FROM canonical_companies c
                 WHERE c.canonical_name=s.company_name AND c.entity_kind='employer' LIMIT 1),
                s.company_id
            )
            WHERE s.batch_id=?
            """,
            (batch_id,),
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO canonical_companies (
                company_id, canonical_name, entity_kind, provenance_url, created_at, updated_at
            )
            SELECT company_id, company_name, 'employer', '', MIN(observed_at), MAX(observed_at)
            FROM acquisition_ingest_staging
            WHERE batch_id=? GROUP BY company_id, company_name
            """,
            (batch_id,),
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO company_identity_keys (
                identity_key, company_id, identity_type, source, evidence_json, created_at, updated_at
            )
            SELECT DISTINCT 'target:' || target_id, company_id, 'acquisition_target',
                   'acquisition', json_object('target_id', target_id), observed_at, observed_at
            FROM acquisition_ingest_staging WHERE batch_id=?
            """,
            (batch_id,),
        )
        connection.execute(
            """
            INSERT INTO company_identity_evidence (
                evidence_id, company_id, observed_name, normalized_name, identity_key,
                target_id, source_observation_id, evidence_type, evidence_url,
                evidence_json, confidence, link_state, review_required, created_at
            )
            SELECT 'company_identity_evidence_' || lower(hex(randomblob(16))),
                   s.company_id, s.company_name, lower(trim(s.company_name)),
                   'target:' || s.target_id, s.target_id, '', 'acquisition_target',
                   target.provenance_url, json_object('target_id',s.target_id),
                   1.0, 'linked', 0, MIN(s.observed_at)
            FROM acquisition_ingest_staging s
            JOIN acquisition_targets target ON target.target_id=s.target_id
            WHERE s.batch_id=?
            GROUP BY s.company_id, s.company_name, s.target_id, target.provenance_url
            """,
            (batch_id,),
        )
        profile_inputs = connection.execute(
            """
            SELECT s.company_id, s.target_id, s.payload_json, target.config_json,
                   target.provenance_url, target.display_name, target.source_token,
                   profile.profile_json AS existing_profile_json,
                   profile.created_at AS profile_created_at
            FROM acquisition_ingest_staging s
            JOIN acquisition_targets target ON target.target_id=s.target_id
            LEFT JOIN canonical_company_profiles profile ON profile.company_id=s.company_id
            WHERE s.batch_id=? ORDER BY s.row_number
            """,
            (batch_id,),
        ).fetchall()
        profiles_by_company: dict[str, tuple[Any, ...]] = {}
        company_alias_rows: dict[str, tuple[Any, ...]] = {}
        company_url_rows: dict[tuple[str, str, str], tuple[Any, ...]] = {}
        company_url_occurrence_rows: list[tuple[Any, ...]] = []
        for row in profile_inputs:
            company_id = str(row["company_id"])
            for alias in (str(row["display_name"] or ""), str(row["source_token"] or "")):
                alias_key = company_name_key(alias)
                if alias_key:
                    company_alias_rows.setdefault(
                        alias_key,
                        (f"company_alias_{uuid4().hex}", company_id, alias_key, alias, "target", now, now),
                    )
            if company_id in profiles_by_company:
                continue
            config = _decode(row["config_json"], {})
            configured = config.get("company_profile") or config.get("company")
            payload = _decode(row["payload_json"], {})
            nested = payload.get("company") if isinstance(payload, Mapping) else None
            company_source = dict(configured) if isinstance(configured, Mapping) else (
                dict(nested) if isinstance(nested, Mapping) else {}
            )
            incoming = _company_profile_payload(
                company_source,
                provenance_url=str(row["provenance_url"] or ""),
                verified_at=now,
            )
            existing = _decode(row["existing_profile_json"], {})
            existing_fields = existing.get("fields") if isinstance(existing, Mapping) else {}
            if not isinstance(existing_fields, Mapping):
                existing_fields = {}
            merged_fields: dict[str, Any] = {}
            for field_name in _COMPANY_PROFILE_FIELDS:
                old = existing_fields.get(field_name)
                new = incoming.get("fields", {}).get(field_name)
                old_known = isinstance(old, Mapping) and str(old.get("state") or "") == "known" and old.get("value") not in (None, "", [])
                new_known = isinstance(new, Mapping) and str(new.get("state") or "") == "known" and new.get("value") not in (None, "", [])
                merged_fields[field_name] = dict(new if new_known or not old_known else old)
            profile = {"schema_version": "phase_f_v1", "fields": merged_fields}
            logo = merged_fields.get("logo") if isinstance(merged_fields.get("logo"), Mapping) else {}
            logo_url = str(logo.get("value") or "") if str(logo.get("state") or "") == "known" else ""
            logo_verified_at = str(logo.get("verified_at") or "") if logo_url else ""
            profiles_by_company[company_id] = (
                company_id,
                _json(profile),
                _profile_status_from_payload(profile),
                logo_url,
                logo_verified_at,
                str(row["profile_created_at"] or now),
                now,
            )
            for field_name, url_type in (("website", "homepage"), ("careers_page", "careers")):
                value = company_source.get(field_name)
                original_url, canonical_url, validation_reason = structural_url(value)
                if not canonical_url:
                    continue
                company_url_id = f"company_url_{uuid4().hex}"
                company_url_rows[(company_id, url_type, canonical_url)] = (
                    company_url_id, company_id, url_type, original_url, canonical_url,
                    "official_employer_source", "", now, now, "not_validated", "", 0,
                    "company_identity_v1", now, now, "configured_official",
                    str(validation_reason or ""), "", 1, str(row["target_id"] or ""),
                )
                company_url_occurrence_rows.append((
                    f"company_url_occurrence_{uuid4().hex}", company_id, url_type,
                    original_url, canonical_url, "configured_official",
                    "official_employer_source", "", str(row["target_id"] or ""), "", "",
                    company_url_id,
                    _json({"field": field_name, "provenance_url": str(row["provenance_url"] or "")}),
                    str(validation_reason or ""), "", now,
                ))
        if profiles_by_company:
            connection.executemany(
                """
                INSERT INTO canonical_company_profiles (
                    company_id, profile_json, profile_status, logo_source_url,
                    logo_verified_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(company_id) DO UPDATE SET
                    profile_json=excluded.profile_json,
                    profile_status=excluded.profile_status,
                    logo_source_url=CASE WHEN excluded.logo_source_url!=''
                                         THEN excluded.logo_source_url ELSE canonical_company_profiles.logo_source_url END,
                    logo_verified_at=CASE WHEN excluded.logo_verified_at!=''
                                          THEN excluded.logo_verified_at ELSE canonical_company_profiles.logo_verified_at END,
                    updated_at=excluded.updated_at
                """,
                list(profiles_by_company.values()),
            )
        if company_alias_rows:
            connection.executemany(
                """
                INSERT INTO canonical_company_aliases (
                    alias_id, company_id, alias_key, alias_display, source,
                    confidence, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'verified', ?, ?)
                ON CONFLICT(alias_key) DO UPDATE SET
                    alias_display=excluded.alias_display, source=excluded.source,
                    updated_at=excluded.updated_at
                WHERE canonical_company_aliases.company_id=excluded.company_id
                """,
                list(company_alias_rows.values()),
            )
        if company_url_rows:
            connection.executemany(
                """
                INSERT INTO canonical_company_urls (
                    company_url_id, company_id, url_type, url, canonical_url, source,
                    source_observation_id, first_seen_at, last_seen_at, validation_status,
                    redirect_target, selected_primary, rule_version, created_at, updated_at,
                    url_lifecycle, validation_reason, ignored_reason, occurrence_count, source_target_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(company_id, url_type, canonical_url) DO UPDATE SET
                    last_seen_at=excluded.last_seen_at,
                    source=excluded.source,
                    url_lifecycle=CASE
                        WHEN canonical_company_urls.url_lifecycle='validated' THEN 'validated'
                        ELSE 'configured_official'
                    END,
                    validation_reason=CASE WHEN excluded.validation_reason!=''
                                           THEN excluded.validation_reason ELSE canonical_company_urls.validation_reason END,
                    occurrence_count=canonical_company_urls.occurrence_count+1,
                    source_target_id=excluded.source_target_id,
                    updated_at=excluded.updated_at
                """,
                list(company_url_rows.values()),
            )
            persisted_ids = {
                (str(row["company_id"]), str(row["url_type"]), str(row["canonical_url"])): str(row["company_url_id"])
                for row in connection.execute(
                    "SELECT company_url_id, company_id, url_type, canonical_url FROM canonical_company_urls "
                    "WHERE company_id IN (SELECT company_id FROM acquisition_ingest_staging WHERE batch_id=?)",
                    (batch_id,),
                ).fetchall()
            }
            company_url_occurrence_rows = [
                (*values[:11], persisted_ids[(str(values[1]), str(values[2]), str(values[4]))], *values[12:])
                for values in company_url_occurrence_rows
            ]
            connection.executemany(
                """
                INSERT INTO canonical_company_url_occurrences (
                    occurrence_id, company_id, url_type, url, canonical_url, url_lifecycle,
                    source, source_observation_id, target_id, import_id, checked_in_path,
                    persisted_company_url_id, evidence_json, validation_reason, ignored_reason, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                company_url_occurrence_rows,
            )
        connection.execute(
            """
            INSERT OR IGNORE INTO canonical_jobs (
                canonical_job_id, company_id, identity_key, title, location,
                canonical_url, identity_signature, lifecycle_state, first_seen_at,
                last_seen_at, last_verified_at, absence_count, created_at, updated_at,
                posting_anchor_at, posting_anchor_source, posting_anchor_precision
            )
            SELECT s.resolved_canonical_job_id, s.company_id, s.identity_key, s.title,
                   s.location, s.original_url, s.identity_signature, 'active',
                   s.observed_at, s.observed_at, s.observed_at, 0, s.observed_at,
                   s.observed_at, s.observed_at, 'first_seen_at', 'capture_timestamp'
            FROM acquisition_ingest_staging s
            WHERE s.batch_id=? AND s.projection_action='new'
              AND s.row_number=(SELECT MIN(first.row_number)
                                FROM acquisition_ingest_staging first
                                WHERE first.batch_id=s.batch_id
                                  AND first.resolved_canonical_job_id=s.resolved_canonical_job_id)
            """,
            (batch_id,),
        )
        connection.execute(
            """
            UPDATE canonical_jobs AS j
            SET title=(SELECT s.title FROM acquisition_ingest_staging s
                       WHERE s.batch_id=? AND s.resolved_canonical_job_id=j.canonical_job_id
                         AND s.projection_action IN ('update','unchanged')
                       ORDER BY s.observed_at DESC, s.row_number DESC LIMIT 1),
                location=(SELECT s.location FROM acquisition_ingest_staging s
                          WHERE s.batch_id=? AND s.resolved_canonical_job_id=j.canonical_job_id
                            AND s.projection_action IN ('update','unchanged')
                          ORDER BY s.observed_at DESC, s.row_number DESC LIMIT 1),
                canonical_url=(SELECT s.original_url FROM acquisition_ingest_staging s
                               WHERE s.batch_id=? AND s.resolved_canonical_job_id=j.canonical_job_id
                                 AND s.projection_action IN ('update','unchanged')
                               ORDER BY s.observed_at DESC, s.row_number DESC LIMIT 1),
                identity_signature=(SELECT s.identity_signature FROM acquisition_ingest_staging s
                                    WHERE s.batch_id=? AND s.resolved_canonical_job_id=j.canonical_job_id
                                      AND s.projection_action IN ('update','unchanged')
                                    ORDER BY s.observed_at DESC, s.row_number DESC LIMIT 1),
                lifecycle_state='active', absence_count=0,
                last_seen_at=(SELECT MAX(s.observed_at) FROM acquisition_ingest_staging s
                              WHERE s.batch_id=? AND s.resolved_canonical_job_id=j.canonical_job_id
                                AND s.projection_action IN ('update','unchanged')),
                last_verified_at=(SELECT MAX(s.observed_at) FROM acquisition_ingest_staging s
                                  WHERE s.batch_id=? AND s.resolved_canonical_job_id=j.canonical_job_id
                                    AND s.projection_action IN ('update','unchanged')),
                updated_at=(SELECT MAX(s.observed_at) FROM acquisition_ingest_staging s
                            WHERE s.batch_id=? AND s.resolved_canonical_job_id=j.canonical_job_id
                              AND s.projection_action IN ('update','unchanged'))
            WHERE j.canonical_job_id IN (SELECT s.resolved_canonical_job_id FROM acquisition_ingest_staging s
                          WHERE s.batch_id=? AND s.projection_action IN ('update','unchanged'))
            """,
            (batch_id,) * 8,
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO canonical_job_url_aliases (
                alias_id, canonical_job_id, url, source, created_at
            )
            SELECT 'job_alias_' || lower(hex(randomblob(16))), resolved_canonical_job_id,
                   original_url, target_id, observed_at
            FROM acquisition_ingest_staging
            WHERE batch_id=? AND projection_action!='replay'
            """,
            (batch_id,),
        )
        connection.execute(
            """
            UPDATE acquisition_ingest_targets AS target
            SET closed_count=(
                SELECT COUNT(*) FROM job_source_states state
                WHERE state.target_id=target.target_id
                  AND state.lifecycle_state IN ('active','stale','unknown')
                  AND state.last_checked_at<target.observed_at
                  AND state.absence_count+1>=state.grace_attempts
                  AND NOT EXISTS (
                      SELECT 1 FROM acquisition_ingest_snapshot_ids present
                      WHERE present.batch_id=target.batch_id
                        AND present.target_id=target.target_id
                        AND present.external_job_id=state.external_job_id
                  )
            )
            WHERE target.batch_id=? AND target.complete_snapshot=1
              AND target.valid_snapshot=1 AND target.closure_safe=1
            """,
            (batch_id,),
        )
        connection.execute(
            """
            UPDATE job_source_states AS state
            SET absence_count=absence_count+1,
                lifecycle_state=CASE WHEN absence_count+1>=grace_attempts THEN 'closed' ELSE 'stale' END,
                last_checked_at=(SELECT target.observed_at FROM acquisition_ingest_targets target
                                 WHERE target.batch_id=? AND target.target_id=state.target_id),
                last_cycle_id=(SELECT b.cycle_id FROM acquisition_ingest_batches b WHERE b.batch_id=?),
                updated_at=(SELECT target.observed_at FROM acquisition_ingest_targets target
                            WHERE target.batch_id=? AND target.target_id=state.target_id)
            WHERE state.target_id IN (SELECT target_id FROM acquisition_ingest_targets WHERE batch_id=?)
              AND EXISTS (
                SELECT 1 FROM acquisition_ingest_targets target
                WHERE target.batch_id=? AND target.target_id=state.target_id
                  AND target.complete_snapshot=1 AND target.valid_snapshot=1
                  AND target.closure_safe=1 AND state.last_checked_at<target.observed_at
                  AND state.lifecycle_state IN ('active','stale','unknown')
                  AND NOT EXISTS (
                      SELECT 1 FROM acquisition_ingest_snapshot_ids present
                      WHERE present.batch_id=target.batch_id
                        AND present.target_id=target.target_id
                        AND present.external_job_id=state.external_job_id
                  )
            )
            """,
            (batch_id,) * 5,
        )
        connection.execute(
            """
            UPDATE job_source_states AS state
            SET lifecycle_state='unknown',
                last_checked_at=(SELECT target.observed_at FROM acquisition_ingest_targets target
                                 WHERE target.batch_id=? AND target.target_id=state.target_id),
                last_cycle_id=(SELECT b.cycle_id FROM acquisition_ingest_batches b WHERE b.batch_id=?),
                updated_at=(SELECT target.observed_at FROM acquisition_ingest_targets target
                            WHERE target.batch_id=? AND target.target_id=state.target_id)
            WHERE state.target_id IN (SELECT target_id FROM acquisition_ingest_targets WHERE batch_id=?)
              AND state.lifecycle_state IN ('active','stale') AND EXISTS (
                SELECT 1 FROM acquisition_ingest_targets target
                WHERE target.batch_id=? AND target.target_id=state.target_id
                  AND target.valid_snapshot=0 AND state.last_checked_at<target.observed_at
            )
            """,
            (batch_id,) * 5,
        )
        connection.execute(
            """
            UPDATE canonical_jobs AS job
            SET lifecycle_state=CASE
                    WHEN EXISTS (SELECT 1 FROM job_source_states s
                                 WHERE s.canonical_job_id=job.canonical_job_id
                                   AND s.lifecycle_state='active') THEN 'active'
                    WHEN EXISTS (SELECT 1 FROM job_source_states s
                                 WHERE s.canonical_job_id=job.canonical_job_id
                                   AND s.lifecycle_state='stale') THEN 'stale'
                    WHEN EXISTS (SELECT 1 FROM job_source_states s
                                 WHERE s.canonical_job_id=job.canonical_job_id)
                     AND NOT EXISTS (SELECT 1 FROM job_source_states s
                                     WHERE s.canonical_job_id=job.canonical_job_id
                                       AND s.lifecycle_state!='closed') THEN 'closed'
                    ELSE 'unknown'
                END,
                updated_at=CASE
                    WHEN updated_at>(SELECT MAX(target.observed_at)
                                     FROM acquisition_ingest_targets target
                                     JOIN job_source_states s ON s.target_id=target.target_id
                                     WHERE target.batch_id=?
                                       AND s.canonical_job_id=job.canonical_job_id)
                    THEN updated_at
                    ELSE COALESCE((SELECT MAX(target.observed_at)
                                   FROM acquisition_ingest_targets target
                                   JOIN job_source_states s ON s.target_id=target.target_id
                                   WHERE target.batch_id=?
                                     AND s.canonical_job_id=job.canonical_job_id), updated_at)
                END
            WHERE job.canonical_job_id IN (
                SELECT state.canonical_job_id FROM acquisition_ingest_targets target
                JOIN job_source_states state ON state.target_id=target.target_id
                WHERE target.batch_id=?
            )
            """,
            (batch_id,) * 3,
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO canonical_job_external_ids (
                external_id_id, canonical_job_id, source_id, external_job_id,
                first_seen_at, last_seen_at
            )
            SELECT 'external_id_' || lower(hex(randomblob(16))), resolved_canonical_job_id,
                   target_id, external_job_id, observed_at, observed_at
            FROM acquisition_ingest_staging
            WHERE batch_id=? AND projection_action!='replay'
            """,
            (batch_id,),
        )
        connection.execute(
            """
            UPDATE canonical_job_external_ids AS e
            SET last_seen_at=(SELECT MAX(s.observed_at) FROM acquisition_ingest_staging s
                              WHERE s.batch_id=? AND s.target_id=e.source_id
                                AND s.external_job_id=e.external_job_id)
            WHERE (e.source_id, e.external_job_id) IN (
                SELECT target_id, external_job_id FROM acquisition_ingest_staging WHERE batch_id=?
            ) AND EXISTS (SELECT 1 FROM acquisition_ingest_staging s
                          WHERE s.batch_id=? AND s.target_id=e.source_id
                            AND s.external_job_id=e.external_job_id
                            AND s.observed_at>e.last_seen_at)
            """,
            (batch_id,) * 3,
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO job_source_observations (
                observation_id, canonical_job_id, target_id, cycle_id, task_id,
                external_job_id, original_url, apply_url, source_ats, content_hash,
                payload_json, observed_at, active, source_display_name, source_token,
                source_connector, application_url, application_classification,
                quality_warnings_json, raw_payload_json, raw_content_hash, rule_version
            )
            SELECT observation_id, resolved_canonical_job_id, target_id, cycle_id, task_id,
                   external_job_id, original_url, original_url,
                   COALESCE(json_extract(payload_json,'$.source_ats'),''), content_hash,
                   payload_json, observed_at, 1,
                   COALESCE(json_extract(payload_json,'$.source_display_name'),''),
                   COALESCE(json_extract(payload_json,'$.source_token'),''),
                   COALESCE(json_extract(payload_json,'$.source_ats'),''), application_url,
                   COALESCE(json_extract(payload_json,'$.application_destination.classification'),'unknown'),
                   quality_warnings_json, raw_payload_json, raw_content_hash, rule_version
            FROM acquisition_ingest_staging
            WHERE batch_id=? AND projection_action!='replay'
            """,
            (batch_id,),
        )
        connection.execute(
            """INSERT OR IGNORE INTO job_source_observation_presence
                (observation_id,cycle_id,task_id,observed_at)
                SELECT s.observation_id,s.cycle_id,s.task_id,s.observed_at
                FROM acquisition_ingest_staging s JOIN job_source_observations o
                    ON o.observation_id=s.observation_id
                WHERE s.batch_id=? AND s.projection_action!='replay' AND o.cycle_id!=s.cycle_id""",
            (batch_id,),
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO job_source_states (
                source_state_id, target_id, canonical_job_id, external_job_id,
                lifecycle_state, absence_count, grace_attempts, last_seen_at,
                last_checked_at, last_cycle_id, updated_at
            )
            SELECT 'source_state_' || lower(hex(randomblob(16))), target_id,
                   resolved_canonical_job_id, external_job_id, 'active', 0,
                   grace_attempts, observed_at, observed_at, cycle_id, observed_at
            FROM acquisition_ingest_staging
            WHERE batch_id=? AND projection_action NOT IN ('replay','stale')
            """,
            (batch_id,),
        )
        connection.execute(
            """
            UPDATE job_source_states AS state
            SET canonical_job_id=(SELECT s.resolved_canonical_job_id FROM acquisition_ingest_staging s
                                  WHERE s.batch_id=? AND s.target_id=state.target_id
                                    AND s.external_job_id=state.external_job_id
                                  ORDER BY s.observed_at DESC LIMIT 1),
                lifecycle_state='active', absence_count=0,
                grace_attempts=(SELECT s.grace_attempts FROM acquisition_ingest_staging s
                                WHERE s.batch_id=? AND s.target_id=state.target_id
                                  AND s.external_job_id=state.external_job_id
                                ORDER BY s.observed_at DESC LIMIT 1),
                last_seen_at=(SELECT MAX(s.observed_at) FROM acquisition_ingest_staging s
                              WHERE s.batch_id=? AND s.target_id=state.target_id
                                AND s.external_job_id=state.external_job_id),
                last_checked_at=(SELECT MAX(s.observed_at) FROM acquisition_ingest_staging s
                                 WHERE s.batch_id=? AND s.target_id=state.target_id
                                   AND s.external_job_id=state.external_job_id),
                last_cycle_id=(SELECT s.cycle_id FROM acquisition_ingest_staging s
                               WHERE s.batch_id=? AND s.target_id=state.target_id
                                 AND s.external_job_id=state.external_job_id LIMIT 1),
                updated_at=(SELECT MAX(s.observed_at) FROM acquisition_ingest_staging s
                            WHERE s.batch_id=? AND s.target_id=state.target_id
                              AND s.external_job_id=state.external_job_id)
            WHERE (state.target_id, state.external_job_id) IN (
                SELECT target_id, external_job_id FROM acquisition_ingest_staging WHERE batch_id=?
            ) AND EXISTS (SELECT 1 FROM acquisition_ingest_staging s
                          WHERE s.batch_id=? AND s.target_id=state.target_id
                            AND s.external_job_id=state.external_job_id
                            AND s.projection_action NOT IN ('replay','stale')
                            AND s.observed_at>state.last_checked_at)
            """,
            (batch_id,) * 8,
        )
        # Source-state upserts above may reactivate a canonical job. Recompute
        # after both absence processing and present-row projection so a late
        # source cannot leave the canonical lifecycle stale.
        connection.execute(
            """
            UPDATE canonical_jobs AS job
            SET lifecycle_state=CASE
                    WHEN EXISTS (SELECT 1 FROM job_source_states s
                                 WHERE s.canonical_job_id=job.canonical_job_id
                                   AND s.lifecycle_state='active') THEN 'active'
                    WHEN EXISTS (SELECT 1 FROM job_source_states s
                                 WHERE s.canonical_job_id=job.canonical_job_id
                                   AND s.lifecycle_state='stale') THEN 'stale'
                    WHEN EXISTS (SELECT 1 FROM job_source_states s
                                 WHERE s.canonical_job_id=job.canonical_job_id)
                     AND NOT EXISTS (SELECT 1 FROM job_source_states s
                                     WHERE s.canonical_job_id=job.canonical_job_id
                                       AND s.lifecycle_state!='closed') THEN 'closed'
                    ELSE 'unknown'
                END,
                updated_at=CASE
                    WHEN updated_at>(SELECT MAX(target.observed_at)
                                     FROM acquisition_ingest_targets target
                                     JOIN job_source_states s ON s.target_id=target.target_id
                                     WHERE target.batch_id=?
                                       AND s.canonical_job_id=job.canonical_job_id)
                    THEN updated_at
                    ELSE COALESCE((SELECT MAX(target.observed_at)
                                   FROM acquisition_ingest_targets target
                                   JOIN job_source_states s ON s.target_id=target.target_id
                                   WHERE target.batch_id=?
                                     AND s.canonical_job_id=job.canonical_job_id), updated_at)
                END
            WHERE job.canonical_job_id IN (
                SELECT state.canonical_job_id FROM acquisition_ingest_targets target
                JOIN job_source_states state ON state.target_id=target.target_id
                WHERE target.batch_id=?
            )
            """,
            (batch_id,) * 3,
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO job_posting_versions (
                version_id, canonical_job_id, version_number, content_hash, title,
                description, location, apply_url, source_observation_id, payload_json, created_at
            )
            SELECT s.version_id, s.resolved_canonical_job_id,
                   COALESCE((SELECT MAX(v.version_number) FROM job_posting_versions v
                             WHERE v.canonical_job_id=s.resolved_canonical_job_id),0)+1,
                   s.content_hash, s.title, s.description, s.location, s.application_url,
                   s.observation_id, s.payload_json, s.observed_at
            FROM acquisition_ingest_staging s
            WHERE s.batch_id=? AND s.projection_action IN ('new','update')
              AND s.row_number=(SELECT MAX(latest.row_number)
                                FROM acquisition_ingest_staging latest
                                WHERE latest.batch_id=s.batch_id
                                  AND latest.resolved_canonical_job_id=s.resolved_canonical_job_id
                                  AND latest.projection_action IN ('new','update'))
              AND NOT EXISTS (
                  SELECT 1 FROM job_posting_versions v
                  LEFT JOIN acquisition_version_quality q ON q.version_id=v.version_id
                  WHERE v.canonical_job_id=s.resolved_canonical_job_id
                    AND COALESCE(NULLIF(q.stable_content_hash,''),v.content_hash)=s.content_hash
              )
            """,
            (batch_id,),
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO acquisition_version_quality (
                version_id, canonical_job_id, stable_content_hash, redundant, report_json, calculated_at
            )
            SELECT v.version_id, v.canonical_job_id, v.content_hash, 0, '{}', v.created_at
            FROM job_posting_versions v
            JOIN acquisition_ingest_staging s ON s.version_id=v.version_id
            WHERE s.batch_id=?
            """,
            (batch_id,),
        )
        connection.execute(
            """
            UPDATE canonical_jobs AS j
            SET current_version_id=(SELECT v.version_id FROM job_posting_versions v
                                    LEFT JOIN acquisition_version_quality q ON q.version_id=v.version_id
                                    JOIN acquisition_ingest_staging latest
                                      ON latest.resolved_canonical_job_id=v.canonical_job_id
                                     AND COALESCE(NULLIF(q.stable_content_hash,''),v.content_hash)=latest.content_hash
                                    WHERE v.canonical_job_id=j.canonical_job_id AND latest.batch_id=?
                                      AND latest.projection_action IN ('new','update','unchanged')
                                    ORDER BY latest.observed_at DESC,latest.row_number DESC,v.version_number DESC LIMIT 1)
            WHERE j.canonical_job_id IN (SELECT s.resolved_canonical_job_id FROM acquisition_ingest_staging s
                          WHERE s.batch_id=? AND s.projection_action IN ('new','update','unchanged'))
            """,
            (batch_id,batch_id),
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO acquisition_rule_outputs (
                output_id, execution_id, entity_kind, entity_id, source_observation_id,
                stage_name, rule_version, semantic_hash, output_json, created_at
            )
            SELECT 'rule_output_' || lower(hex(randomblob(16))), s.cycle_id, 'job',
                   s.resolved_canonical_job_id, s.observation_id, 'normalization',
                   COALESCE(NULLIF(json_extract(s.unified_mapping_json,'$.rule_version'),''),s.rule_version),
                   s.unified_mapping_hash,
                   json_patch(COALESCE(json_extract(s.payload_json,'$.unified_mapping'),'{}'),
                              (SELECT json_group_object(key,value) FROM json_each(s.payload_json)
                               WHERE key GLOB 'storage_evidence_*')),
                   s.observed_at
            FROM acquisition_ingest_staging s
            WHERE s.batch_id=? AND s.projection_action IN ('new','update','unchanged')
              AND NOT EXISTS (
                  SELECT 1 FROM acquisition_rule_outputs previous
                  WHERE previous.entity_kind='job' AND previous.entity_id=s.resolved_canonical_job_id
                    AND previous.stage_name='normalization' AND previous.semantic_hash=s.unified_mapping_hash
              )
            """,
            (batch_id,),
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO acquisition_field_provenance (
                provenance_id, entity_kind, entity_id, field_name, source_observation_id,
                raw_value_json, normalized_value_json, state, source, source_field,
                extraction_method, evidence_json, confidence, observed_at, rule_version,
                selected, selection_reason, created_at
            )
            SELECT 'field_provenance_' || lower(hex(randomblob(16))), 'job',
                   s.resolved_canonical_job_id, field.key, s.observation_id,
                   json_quote(json_extract(field.value,'$.raw_value')),
                   json_quote(json_extract(field.value,'$.normalized_value')),
                   COALESCE(json_extract(field.value,'$.state'),'unknown'),
                   COALESCE(json_extract(field.value,'$.source'),''),
                   COALESCE(json_extract(field.value,'$.source_field'),''),
                   COALESCE(json_extract(field.value,'$.extraction_method'),''),
                   json_quote(json_extract(field.value,'$.evidence')),
                   COALESCE(json_extract(field.value,'$.confidence'),0),
                   COALESCE(NULLIF(json_extract(field.value,'$.observed_at'),''),s.observed_at),
                   COALESCE(NULLIF(json_extract(s.unified_mapping_json,'$.rule_version'),''),s.rule_version),
                   CASE WHEN json_extract(field.value,'$.state') IN ('present','inferred') THEN 1 ELSE 0 END,
                   CASE WHEN json_extract(field.value,'$.state') IN ('present','inferred')
                        THEN 'latest evidence-backed candidate' ELSE 'no evidence-backed value' END,
                   s.observed_at
            FROM acquisition_ingest_staging s,
                 json_each(COALESCE(json_extract(s.unified_mapping_json,'$.fields'),'{}')) AS field
            WHERE s.batch_id=? AND s.projection_action IN ('new','update','unchanged')
              AND EXISTS (SELECT 1 FROM acquisition_rule_outputs output
                          WHERE output.entity_kind='job' AND output.entity_id=s.resolved_canonical_job_id
                            AND output.source_observation_id=s.observation_id AND output.stage_name='normalization')
              AND (COALESCE(json_extract(field.value,'$.state'),'unknown') NOT IN ('missing','unknown')
                   OR COALESCE(json_quote(json_extract(field.value,'$.raw_value')),'null') NOT IN ('null','[]','{}','""')
                   OR COALESCE(json_quote(json_extract(field.value,'$.normalized_value')),'null') NOT IN ('null','[]','{}','""')
                   OR COALESCE(json_quote(json_extract(field.value,'$.evidence')),'null') NOT IN ('null','[]','{}','""'))
            """,
            (batch_id,),
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO acquisition_field_provenance (
                provenance_id, entity_kind, entity_id, field_name, source_observation_id,
                raw_value_json, normalized_value_json, state, source, source_field,
                extraction_method, evidence_json, confidence, observed_at, rule_version,
                selected, selection_reason, created_at
            )
            SELECT 'field_provenance_' || lower(hex(randomblob(16))), 'company',
                   s.company_id, field.key, s.observation_id,
                   json_quote(json_extract(field.value,'$.raw_value')),
                   json_quote(json_extract(field.value,'$.normalized_value')),
                   COALESCE(json_extract(field.value,'$.state'),'unknown'),
                   COALESCE(json_extract(field.value,'$.source'),''),
                   COALESCE(json_extract(field.value,'$.source_field'),''),
                   COALESCE(json_extract(field.value,'$.extraction_method'),''),
                   json_quote(json_extract(field.value,'$.evidence')),
                   COALESCE(json_extract(field.value,'$.confidence'),0),
                   COALESCE(NULLIF(json_extract(field.value,'$.observed_at'),''),s.observed_at),
                   COALESCE(NULLIF(json_extract(s.unified_mapping_json,'$.rule_version'),''),s.rule_version),
                   CASE WHEN json_extract(field.value,'$.state') IN ('present','inferred') THEN 1 ELSE 0 END,
                   CASE WHEN json_extract(field.value,'$.state') IN ('present','inferred')
                        THEN 'latest evidence-backed candidate' ELSE 'no evidence-backed value' END,
                   s.observed_at
            FROM acquisition_ingest_staging s,
                 json_each(COALESCE(json_extract(s.unified_mapping_json,'$.company_fields'),'{}')) AS field
            WHERE s.batch_id=? AND s.projection_action IN ('new','update','unchanged')
              AND EXISTS (SELECT 1 FROM acquisition_rule_outputs output
                          WHERE output.entity_kind='job' AND output.entity_id=s.resolved_canonical_job_id
                            AND output.source_observation_id=s.observation_id AND output.stage_name='normalization')
              AND (COALESCE(json_extract(field.value,'$.state'),'unknown') NOT IN ('missing','unknown')
                   OR COALESCE(json_quote(json_extract(field.value,'$.raw_value')),'null') NOT IN ('null','[]','{}','""')
                   OR COALESCE(json_quote(json_extract(field.value,'$.normalized_value')),'null') NOT IN ('null','[]','{}','""')
                   OR COALESCE(json_quote(json_extract(field.value,'$.evidence')),'null') NOT IN ('null','[]','{}','""'))
            """,
            (batch_id,),
        )
        connection.execute(
            """
            INSERT INTO acquisition_completeness_reports (
                report_id, entity_kind, entity_id, rule_version, state, report_json, calculated_at
            )
            SELECT 'completeness_' || lower(hex(randomblob(16))), 'job',
                   s.resolved_canonical_job_id,
                   COALESCE(NULLIF(json_extract(s.unified_mapping_json,'$.rule_version'),''),s.rule_version),
                   CASE WHEN EXISTS (
                       SELECT 1
                       FROM json_each(COALESCE(json_extract(s.unified_mapping_json,'$.fields'),'{}')) field
                       WHERE COALESCE(json_extract(field.value,'$.state'),'unknown')!='present'
                   ) THEN 'warning' ELSE 'complete' END,
                   json_object(
                       'schema_version','field_matrix_v1',
                       'rule_version',COALESCE(NULLIF(json_extract(s.unified_mapping_json,'$.rule_version'),''),s.rule_version),
                       'report_only',json('true'),
                       'fields',json(COALESCE((
                           SELECT json_group_object(field.key, json_object(
                               'state',COALESCE(json_extract(field.value,'$.state'),'unknown'),
                               'confidence',COALESCE(json_extract(field.value,'$.confidence'),0),
                               'source',json_extract(field.value,'$.source')
                           ))
                           FROM json_each(COALESCE(json_extract(s.unified_mapping_json,'$.fields'),'{}')) field
                       ),'{}')),
                       'rollup',json_object(
                           'present',(SELECT COUNT(*) FROM json_each(COALESCE(json_extract(s.unified_mapping_json,'$.fields'),'{}')) field
                                      WHERE json_extract(field.value,'$.state')='present'),
                           'total',(SELECT COUNT(*) FROM json_each(COALESCE(json_extract(s.unified_mapping_json,'$.fields'),'{}')))
                       )
                   ),
                   s.observed_at
            FROM acquisition_ingest_staging s
            WHERE s.batch_id=? AND s.projection_action IN ('new','update','unchanged')
              AND s.row_number=(SELECT MAX(latest.row_number)
                                FROM acquisition_ingest_staging latest
                                WHERE latest.batch_id=s.batch_id
                                  AND latest.resolved_canonical_job_id=s.resolved_canonical_job_id
                                  AND latest.projection_action IN ('new','update','unchanged'))
            ON CONFLICT(entity_kind, entity_id, rule_version) DO UPDATE SET
                state=excluded.state,
                report_json=excluded.report_json,
                calculated_at=excluded.calculated_at
            """,
            (batch_id,),
        )
        connection.execute(
            """
            UPDATE canonical_jobs AS job
            SET published_at=COALESCE(NULLIF((SELECT json_extract(s.unified_mapping_json,'$.timestamps.published_at.normalized_value')
                                              FROM acquisition_ingest_staging s
                                              WHERE s.batch_id=? AND s.resolved_canonical_job_id=job.canonical_job_id
                                              ORDER BY s.observed_at DESC LIMIT 1),''),published_at),
                source_updated_at=COALESCE(NULLIF((SELECT json_extract(s.unified_mapping_json,'$.timestamps.updated_at.normalized_value')
                                                   FROM acquisition_ingest_staging s
                                                   WHERE s.batch_id=? AND s.resolved_canonical_job_id=job.canonical_job_id
                                                   ORDER BY s.observed_at DESC LIMIT 1),''),source_updated_at),
                closed_at=COALESCE(NULLIF((SELECT json_extract(s.unified_mapping_json,'$.timestamps.closed_at.normalized_value')
                                           FROM acquisition_ingest_staging s
                                           WHERE s.batch_id=? AND s.resolved_canonical_job_id=job.canonical_job_id
                                           ORDER BY s.observed_at DESC LIMIT 1),''),closed_at),
                last_reprocessed_at=(SELECT MAX(s.observed_at) FROM acquisition_ingest_staging s
                                     WHERE s.batch_id=? AND s.resolved_canonical_job_id=job.canonical_job_id)
            WHERE job.canonical_job_id IN (SELECT s.resolved_canonical_job_id FROM acquisition_ingest_staging s
                          WHERE s.batch_id=? AND s.projection_action IN ('new','update','unchanged'))
            """,
            (batch_id,) * 5,
        )
        counts = {
            str(row["projection_action"]): int(row["count"])
            for row in connection.execute(
                "SELECT projection_action, COUNT(*) AS count FROM acquisition_ingest_staging "
                "WHERE batch_id=? GROUP BY projection_action",
                (batch_id,),
            ).fetchall()
        }
        connection.execute(
            """
            UPDATE acquisition_tasks AS task
            SET status=CASE WHEN (SELECT t.closure_safe FROM acquisition_ingest_targets t
                                  WHERE t.batch_id=? AND t.task_id=task.task_id)=1
                            THEN 'completed' ELSE 'partial' END,
                completed_at=(SELECT t.observed_at FROM acquisition_ingest_targets t
                              WHERE t.batch_id=? AND t.task_id=task.task_id),
                complete_snapshot=(SELECT t.complete_snapshot FROM acquisition_ingest_targets t
                                   WHERE t.batch_id=? AND t.task_id=task.task_id),
                valid_snapshot=(SELECT t.valid_snapshot FROM acquisition_ingest_targets t
                                WHERE t.batch_id=? AND t.task_id=task.task_id),
                credible_evidence=(SELECT t.closure_safe FROM acquisition_ingest_targets t
                                   WHERE t.batch_id=? AND t.task_id=task.task_id),
                requests_avoided=0, credits_avoided=0,
                jobs_observed=(SELECT COUNT(*) FROM acquisition_ingest_staging s
                               WHERE s.batch_id=? AND s.task_id=task.task_id
                                 AND s.projection_action!='replay'),
                jobs_new=(SELECT COUNT(*) FROM acquisition_ingest_staging s
                          WHERE s.batch_id=? AND s.task_id=task.task_id
                            AND s.projection_action='new'),
                jobs_updated=(SELECT COUNT(*) FROM acquisition_ingest_staging s
                              WHERE s.batch_id=? AND s.task_id=task.task_id
                                AND s.projection_action='update'),
                jobs_unchanged=(SELECT COUNT(*) FROM acquisition_ingest_staging s
                                WHERE s.batch_id=? AND s.task_id=task.task_id
                                  AND s.projection_action IN ('unchanged','replay')),
                jobs_closed=(SELECT t.closed_count FROM acquisition_ingest_targets t
                             WHERE t.batch_id=? AND t.task_id=task.task_id),
                jobs_rejected=(SELECT t.rejected_count FROM acquisition_ingest_targets t
                               WHERE t.batch_id=? AND t.task_id=task.task_id),
                jobs_duplicates=(SELECT t.duplicate_count FROM acquisition_ingest_targets t
                                 WHERE t.batch_id=? AND t.task_id=task.task_id),
                reconciliation_json='{}', quality_warnings_json='[]',
                collection_metadata_json=(SELECT json_object(
                    'producer_bridge', json('true'), 'source', t.source,
                    'unresolved_observations', t.unresolved_count,
                    'complete_snapshot', json(CASE WHEN t.complete_snapshot=1 THEN 'true' ELSE 'false' END),
                    'closure_safe', json(CASE WHEN t.closure_safe=1 THEN 'true' ELSE 'false' END)
                ) FROM acquisition_ingest_targets t
                  WHERE t.batch_id=? AND t.task_id=task.task_id),
                error_code='', error_message='', last_error_code='', last_error_message='',
                lease_owner='', lease_token='', lease_expires_at='',
                updated_at=(SELECT t.observed_at FROM acquisition_ingest_targets t
                            WHERE t.batch_id=? AND t.task_id=task.task_id)
            WHERE task.task_id IN (SELECT t.task_id FROM acquisition_ingest_targets t
                          WHERE t.batch_id=?)
            """,
            (batch_id,) * 15,
        )
        target_results = {
            str(row["target_id"]): {
                "observed": int(row["observed"] or 0),
                "new": int(row["new_count"] or 0),
                "updated": int(row["updated_count"] or 0),
                "unchanged": int(row["unchanged_count"] or 0),
                "stale_ignored": int(row["stale_count"] or 0),
                "complete_snapshot": bool(row["complete_snapshot"]),
                "valid_snapshot": bool(row["valid_snapshot"]),
                "closure_safe": bool(row["closure_safe"]),
                "closed": int(row["closed_count"] or 0),
                "rejected": int(row["rejected_count"] or 0),
                "duplicates": int(row["duplicate_count"] or 0),
                "quality_warnings": [],
            }
            for row in connection.execute(
                """
                SELECT t.target_id, t.complete_snapshot, t.valid_snapshot, t.closure_safe,
                       t.closed_count, t.rejected_count, t.duplicate_count,
                       SUM(CASE WHEN s.projection_action!='replay' THEN 1 ELSE 0 END) AS observed,
                       SUM(CASE WHEN s.projection_action='new' THEN 1 ELSE 0 END) AS new_count,
                       SUM(CASE WHEN s.projection_action='update' THEN 1 ELSE 0 END) AS updated_count,
                       SUM(CASE WHEN s.projection_action='stale' THEN 1 ELSE 0 END) AS stale_count,
                       SUM(CASE WHEN s.projection_action IN ('unchanged','replay') THEN 1 ELSE 0 END) AS unchanged_count
                FROM acquisition_ingest_targets t
                LEFT JOIN acquisition_ingest_staging s
                  ON s.batch_id=t.batch_id AND s.target_id=t.target_id
                WHERE t.batch_id=? GROUP BY t.target_id
                """,
                (batch_id,),
            ).fetchall()
        }
        connection.execute("DELETE FROM acquisition_ingest_batches WHERE batch_id=?", (batch_id,))
        return {"batch_id": batch_id, "actions": counts, "targets": target_results, "committed_at": now}

    @catalog_writer
    def ingest_snapshots_bulk(
        self,
        snapshots: Iterable[Mapping[str, Any]],
        *,
        batch_id: str = "",
    ) -> dict[str, Any]:
        """Atomically stage and project a bounded producer snapshot group."""

        rows = [dict(item) for item in snapshots]
        stable_batch_id = str(batch_id or f"ingest_batch_{uuid4().hex}")

        def ingest(connection):
            active_connection = (
                _BulkTraceConnection(connection, stable_batch_id)
                if os.getenv("RUNR_PUBLISHER_TRACE_BULK_SQL", "").strip() == "1"
                else connection
            )
            staged = self._stage_producer_ingest_batch(active_connection, rows, batch_id=stable_batch_id)
            if (
                staged["jobs"] > 0
                and staged["actions"] == {"replay": staged["jobs"]}
                and all(not bool(row.get("closure_safe")) for row in rows)
            ):
                target_results = {
                    str(row["target_id"]): {
                        "observed": 0,
                        "new": 0,
                        "updated": 0,
                        "unchanged": int(row["replay_count"] or 0),
                        "stale_ignored": 0,
                        "complete_snapshot": bool(row["complete_snapshot"]),
                        "valid_snapshot": bool(row["valid_snapshot"]),
                        "closure_safe": bool(row["closure_safe"]),
                        "closed": 0,
                        "rejected": int(row["rejected_count"] or 0),
                        "duplicates": int(row["duplicate_count"] or 0),
                        "quality_warnings": [],
                    }
                    for row in active_connection.execute(
                        """
                        SELECT target.target_id, target.complete_snapshot, target.valid_snapshot,
                               target.closure_safe, target.rejected_count, target.duplicate_count,
                               COUNT(staging.row_number) AS replay_count
                        FROM acquisition_ingest_targets target
                        LEFT JOIN acquisition_ingest_staging staging
                          ON staging.batch_id=target.batch_id AND staging.target_id=target.target_id
                        WHERE target.batch_id=? GROUP BY target.target_id
                        """,
                        (stable_batch_id,),
                    ).fetchall()
                }
                active_connection.execute(
                    "DELETE FROM acquisition_ingest_batches WHERE batch_id=?",
                    (stable_batch_id,),
                )
                return {
                    "batch_id": stable_batch_id,
                    "actions": dict(staged["actions"]),
                    "targets": target_results,
                    "committed_at": utc_now_iso(),
                    "companies": staged["companies"],
                    "jobs": staged["jobs"],
                }
            projected = self._project_producer_ingest_batch(active_connection, batch_id=stable_batch_id)
            return {**projected, "companies": staged["companies"], "jobs": staged["jobs"]}

        return self._run_transaction(ingest)

    @catalog_writer
    def ingest_snapshot(
        self,
        *,
        cycle_id: str,
        task_id: str,
        target_id: str,
        jobs: Iterable[Mapping[str, Any]],
        complete_snapshot: bool,
        valid_snapshot: bool,
        closure_safe: bool | None = None,
        observed_at: str = "",
        snapshot_external_ids: Iterable[str] | None = None,
        lease_owner: str = "",
        lease_token: str = "",
        attempt_count: int | None = None,
    ) -> dict[str, int | bool]:
        now = str(observed_at or utc_now_iso())
        if lease_token:
            self.assert_task_lease(
                task_id,
                lease_owner=lease_owner,
                lease_token=lease_token,
                attempt_count=attempt_count,
            )
        job_rows = [dict(job) for job in jobs]
        closure_permitted = (
            closure_safe is True and complete_snapshot is True and valid_snapshot is True
        )

        # Keep remote libSQL projection transactions bounded. Intermediate
        # batches never apply absence/lifecycle decisions; the final batch
        # receives the complete source ID set so closure remains safe. A
        # retry of a partially committed cycle is idempotent by target/cycle/
        # external ID observation identity.
        if database_target_info(self.db_path).get("target_backend") == "libsql" and len(job_rows) > 25:
            all_external_ids = list(snapshot_external_ids) if snapshot_external_ids is not None else [
                str(job.get("job_id") or job.get("external_job_id") or job.get("id") or "").strip()
                for job in job_rows
            ]
            combined: dict[str, Any] = {
                "observed": 0,
                "new": 0,
                "updated": 0,
                "unchanged": 0,
                "stale_ignored": 0,
                "closed": 0,
                "rejected": 0,
                "duplicates": 0,
                "applicant_snapshots_blocked": 0,
                "quality_warnings": [],
            }
            batches = [job_rows[index : index + 25] for index in range(0, len(job_rows), 25)]
            for index, batch in enumerate(batches):
                result = self.ingest_snapshot(
                    cycle_id=cycle_id,
                    task_id=task_id,
                    target_id=target_id,
                    jobs=batch,
                    complete_snapshot=bool(complete_snapshot and index == len(batches) - 1),
                    valid_snapshot=bool(valid_snapshot if index == len(batches) - 1 else True),
                    closure_safe=closure_permitted if index == len(batches) - 1 else False,
                    observed_at=observed_at,
                    snapshot_external_ids=all_external_ids if index == len(batches) - 1 else None,
                    lease_owner=lease_owner,
                    lease_token=lease_token,
                    attempt_count=attempt_count,
                )
                for key in ("observed", "new", "updated", "unchanged", "stale_ignored", "closed", "rejected", "duplicates", "applicant_snapshots_blocked"):
                    combined[key] += int(result.get(key) or 0)
                combined["quality_warnings"].extend(result.get("quality_warnings") or [])
            combined["valid_snapshot"] = bool(valid_snapshot)
            combined["complete_snapshot"] = bool(complete_snapshot)
            return combined

        def ingest(connection):
            target_row = connection.execute(
                "SELECT * FROM acquisition_targets WHERE target_id = ?", (target_id,)
            ).fetchone()
            if target_row is None:
                raise KeyError(f"Acquisition target '{target_id}' not found.")
            target = _dict_row(target_row)
            target_for_gate = {
                "target_id": target_id,
                "target_kind": str(target["target_kind"] or ""),
                "connector": str(target["connector"] or ""),
                "display_name": str(target["display_name"] or ""),
                "canonical_target_url": str(target["canonical_target_url"] or ""),
                "request_url": str(target["request_url"] or ""),
                "provenance_url": str(target["provenance_url"] or ""),
                "source_token": str(target["source_token"] or ""),
                "config": _decode(target["config_json"], {}),
            }
            applicant_gate = applicant_source_gate(target_for_gate)
            if is_portal_target(target_for_gate):
                audit = portal_audit_gate(target_for_gate)
                if not audit["approved"]:
                    raise ValueError(f"portal_audit_not_passed:{','.join(audit['missing'])}")
            seen_urls: set[str] = set()
            seen_source_ids: set[str] = set()
            all_snapshot_external = {
                str(value).strip()
                for value in (snapshot_external_ids if snapshot_external_ids is not None else [])
                if str(value).strip()
            }
            counts = {
                "observed": 0,
                "new": 0,
                "updated": 0,
                "unchanged": 0,
                "stale_ignored": 0,
                "closed": 0,
                "rejected": 0,
                "duplicates": 0,
                "applicant_snapshots_blocked": 0,
            }
            config = _decode(target.get("config_json"), {})
            absence_grace_attempts = max(
                1,
                int(
                    config.get("absence_grace_attempts")
                    or config.get("source_absence_grace_attempts")
                    or 3
                ),
            )
            target_payload = {**target_for_gate, "target_id": target_id}
            company_name = canonical_employer_name(target_payload) or source_employer_name(str(target["display_name"] or "")) or target_id
            target_kind = str(target.get("target_kind") or "").strip().casefold()
            configured_entity_kind = str(config.get("entity_kind") or "").strip()
            if not configured_entity_kind:
                configured_entity_kind = "fixture" if target_kind == "fixture" else "employer"
            entity_kind = canonical_entity_kind(
                configured_entity_kind,
                target_kind=target_kind,
                quarantined=target.get("quarantined") and target_kind != "fixture",
            )
            company_id = self._ensure_company(
                connection,
                company_name,
                entity_kind,
                now,
                preferred_company_id=str(config.get("canonical_company_id") or ""),
                provenance_url=str(target.get("provenance_url") or ""),
                aliases=(str(target["display_name"] or ""), str(target["source_token"] or "")),
                identity_key=f"target:{target_id}",
                identity_type="acquisition_target",
                identity_evidence={
                    "target_id": target_id,
                    "target_kind": str(target.get("target_kind") or ""),
                    "canonical_target_url": str(target.get("canonical_target_url") or ""),
                },
            )
            company_source: Mapping[str, Any] = {}
            configured_profile = config.get("company_profile") or config.get("company")
            if isinstance(configured_profile, Mapping):
                company_source = dict(configured_profile)
            else:
                for candidate in job_rows:
                    nested_company = candidate.get("company")
                    if isinstance(nested_company, Mapping):
                        company_source = dict(nested_company)
                        break
            self._ensure_company_profile(
                connection,
                company_id,
                company_source,
                now=now,
                provenance_url=str(target.get("provenance_url") or ""),
                persist_configured_urls=bool(configured_profile),
            )
            quality_events: list[dict[str, Any]] = []
            for raw_job in job_rows:
                raw_job = dict(raw_job)
                job = normalize_job_for_ingestion(
                    raw_job,
                    {**target_payload, "canonical_company_name": company_name},
                    observed_at=now,
                )
                source_external_id = str(job.get("job_id") or job.get("external_job_id") or "").strip()
                title = str(job.get("title") or "").strip()
                original_url = canonicalize_url(
                    str(
                        job.get("job_detail_url")
                        or job.get("url")
                        or job.get("link")
                        or job.get("source_url")
                        or job.get("absolute_url")
                        or ""
                    ).strip()
                )
                if not title or not original_url:
                    counts["rejected"] += 1
                    continue
                # The listing URL is the business identity. The source ID is
                # retained only as source metadata and falls back to the URL
                # when a connector does not provide one.
                external_id = source_external_id or original_url
                job["external_id_source"] = "source_field" if source_external_id else "job_url_fallback"
                if original_url in seen_urls:
                    counts["duplicates"] += 1
                    continue
                seen_urls.add(original_url)
                seen_source_ids.add(external_id)
                replay = connection.execute(
                    """
                    SELECT observation_id FROM job_source_observations
                    WHERE target_id=? AND cycle_id=?
                      AND (external_job_id=? OR original_url=?)
                    LIMIT 1
                    """,
                    (target_id, cycle_id, external_id, original_url),
                ).fetchone()
                if replay is not None:
                    # A replay is a no-op: do not create observations, versions,
                    # source aliases, or additional lifecycle transitions.
                    continue
                location_value = job.get("location") or job.get("location_raw") or ""
                if isinstance(location_value, Mapping):
                    location_value = location_value.get("name") or location_value.get("address") or ""
                location = str(location_value).strip()
                identity_key = self._identity_key(company_name, title, location, original_url)
                identity_signature = self._identity_signature(company_name, title, location)
                canonical = self._find_existing_canonical(
                    connection,
                    identity_key=identity_key,
                    identity_signature=identity_signature,
                    original_url=original_url,
                    source_id=target_id,
                    application_url=str(job.get("application_url") or "").strip(),
                    requisition_id=str(
                        job.get("requisition_id")
                        or job.get("requisitionId")
                        or job.get("reference")
                        or ""
                    ).strip(),
                )
                canonical_was_new = canonical is None
                canonical_projection_current = bool(
                    canonical is None
                    or _observation_is_newer(now, str(canonical["last_verified_at"] or ""))
                )
                reopened_from_closed = bool(
                    canonical_projection_current
                    and canonical is not None
                    and str(canonical["lifecycle_state"] or "") == "closed"
                )
                if canonical is None:
                    canonical_id = f"canonical_job_{uuid4().hex}"
                    durable_identity_key = self._unique_identity_key(connection, identity_key)
                    posting_anchor_at, posting_anchor_source, posting_anchor_precision = _posting_anchor(job, now)
                    connection.execute(
                        """
                        INSERT INTO canonical_jobs (
                            canonical_job_id, company_id, identity_key, title, location,
                            canonical_url, identity_signature, lifecycle_state, first_seen_at, last_seen_at,
                            last_verified_at, absence_count, created_at, updated_at,
                            posting_anchor_at, posting_anchor_source, posting_anchor_precision
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, 0, ?, ?, ?, ?, ?)
                        """,
                        (
                            canonical_id,
                            company_id,
                            durable_identity_key,
                            title,
                            location,
                            original_url,
                            identity_signature,
                            now,
                            now,
                            now,
                            now,
                            now,
                            posting_anchor_at,
                            posting_anchor_source,
                            posting_anchor_precision,
                        ),
                    )
                    counts["new"] += 1
                elif canonical_projection_current:
                    canonical_id = str(canonical["canonical_job_id"])
                    previous_hash = self._current_content_hash(connection, canonical_id)
                    payload_hash = self._payload_hash(job)
                    if previous_hash and previous_hash != payload_hash:
                        counts["updated"] += 1
                    else:
                        counts["unchanged"] += 1
                    connection.execute(
                        """
                        UPDATE canonical_jobs
                        SET title=?, location=?, canonical_url=?, identity_signature=?, lifecycle_state='active',
                            last_seen_at=?, last_verified_at=?, absence_count=0, updated_at=?
                        WHERE canonical_job_id = ?
                        """,
                        (title, location, original_url, identity_signature, now, now, now, canonical_id),
                    )
                else:
                    canonical_id = str(canonical["canonical_job_id"])
                    counts["stale_ignored"] += 1
                connection.execute(
                    """
                    INSERT OR IGNORE INTO canonical_job_url_aliases (
                        alias_id, canonical_job_id, url, source, created_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (f"job_alias_{uuid4().hex}", canonical_id, original_url, target_id, now),
                )
                existing_external = connection.execute(
                    """
                    SELECT external_id_id, last_seen_at
                    FROM canonical_job_external_ids
                    WHERE source_id=? AND external_job_id=?
                    """,
                    (target_id, external_id),
                ).fetchone()
                if existing_external is None:
                    connection.execute(
                        """
                        INSERT INTO canonical_job_external_ids (
                            external_id_id, canonical_job_id, source_id, external_job_id,
                            first_seen_at, last_seen_at
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            f"external_id_{uuid4().hex}",
                            canonical_id,
                            target_id,
                            external_id,
                            now,
                            now,
                        ),
                    )
                elif _observation_is_newer(now, str(existing_external["last_seen_at"] or "")):
                    connection.execute(
                        "UPDATE canonical_job_external_ids SET last_seen_at=? WHERE external_id_id=?",
                        (now, str(existing_external["external_id_id"])),
                    )
                related = connection.execute(
                    """
                    SELECT canonical_job_id, lifecycle_state FROM canonical_jobs
                    WHERE company_id = ? AND title = ? AND location = ? AND canonical_job_id != ?
                    ORDER BY first_seen_at LIMIT 1
                    """,
                    (company_id, title, location, canonical_id),
                ).fetchone()
                if related is not None:
                    if canonical_was_new and str(related["lifecycle_state"] or "") == "closed":
                        connection.execute(
                            "UPDATE canonical_jobs SET lifecycle_state='reposted', updated_at=? WHERE canonical_job_id=?",
                            (now, canonical_id),
                        )
                    connection.execute(
                        """
                        INSERT OR IGNORE INTO canonical_job_relationships (
                            relationship_id, canonical_job_id, related_job_id,
                            relationship_type, created_at
                        ) VALUES (?, ?, ?, 'repost', ?)
                        """,
                        (f"job_relationship_{uuid4().hex}", canonical_id, str(related["canonical_job_id"]), now),
                    )
                observation_id = f"observation_{uuid4().hex}"
                payload_hash = self._payload_hash(job)
                raw_content_hash = hashlib.sha256(_json(raw_job).encode("utf-8")).hexdigest()
                reusable = _reusable_source_observation(connection, target_id, external_id, payload_hash)
                if reusable:
                    observation_id = reusable['observation_id']
                    durable_payload = _decode(reusable['payload_json'], {})
                    raw_reference = _decode(reusable['raw_payload_json'], {})
                else:
                    durable_payload, raw_reference = _catalog_storage_payloads(job, raw_job)
                connection.execute(
                    """
                    INSERT OR IGNORE INTO job_source_observations (
                        observation_id, canonical_job_id, target_id, cycle_id, task_id,
                        external_job_id, original_url, apply_url, source_ats,
                        content_hash, payload_json, observed_at, active,
                        source_display_name, source_token, source_connector, application_url,
                        application_classification, quality_warnings_json
                        , raw_payload_json, raw_content_hash, rule_version
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        observation_id,
                        canonical_id,
                        target_id,
                        cycle_id,
                        task_id,
                        external_id,
                        original_url,
                        str(job.get("apply_link") or original_url),
                        str(job.get("source_ats") or ""),
                        payload_hash,
                        _json(durable_payload),
                        now,
                        str(job.get("source_display_name") or target.get("display_name") or ""),
                        str(job.get("source_token") or target.get("source_token") or ""),
                        str(job.get("source_ats") or target.get("connector") or ""),
                        str(job.get("application_url") or ""),
                        str((job.get("application_destination") or {}).get("classification") if isinstance(job.get("application_destination"), Mapping) else "unknown"),
                        _json(list(job.get("quality_warnings") or [])),
                        _json(raw_reference),
                        raw_content_hash,
                        str(job.get("unified_rule_version") or UNIFIED_RULE_VERSION),
                    ),
                )
                persisted_observation = connection.execute(
                    "SELECT observation_id FROM job_source_observations WHERE target_id=? AND cycle_id=? AND external_job_id=?",
                    (target_id, cycle_id, external_id),
                ).fetchone()
                observation_id = str(persisted_observation["observation_id"]) if persisted_observation else observation_id
                if reusable:
                    connection.execute(
                        """INSERT OR IGNORE INTO job_source_observation_presence
                        (observation_id,cycle_id,task_id,observed_at)
                        SELECT observation_id,?,?,? FROM job_source_observations
                        WHERE observation_id=? AND cycle_id!=?""",
                        (cycle_id,task_id,now,observation_id,cycle_id),
                    )
                prior_observation = connection.execute(
                    """
                    SELECT observation_id, canonical_job_id, target_id
                    FROM job_source_observations
                    WHERE canonical_job_id=? AND target_id!=? AND observation_id!=?
                    ORDER BY observed_at DESC, observation_id DESC LIMIT 1
                    """,
                    (canonical_id, target_id, observation_id),
                ).fetchone()
                if prior_observation is not None:
                    connection.execute(
                        """
                        INSERT OR IGNORE INTO job_source_observation_relationships (
                            relationship_id, observation_id, related_observation_id,
                            relationship_type, created_at
                        ) VALUES (?, ?, ?, 'duplicate', ?)
                        """,
                        (
                            f"observation_relationship_{uuid4().hex}",
                            observation_id,
                            str(prior_observation["observation_id"]),
                            now,
                        ),
                    )
                    # Keep the cross-source duplicate relationship visible to
                    # administrators even though the public catalog has one
                    # canonical posting.  The self edge represents two source
                    # observations of the same canonical posting.
                    connection.execute(
                        """
                        INSERT OR IGNORE INTO canonical_job_relationships (
                            relationship_id, canonical_job_id, related_job_id,
                            relationship_type, created_at
                        ) VALUES (?, ?, ?, 'duplicate', ?)
                        """,
                        (
                            f"job_duplicate_{uuid4().hex}",
                            canonical_id,
                            canonical_id,
                            now,
                        ),
                    )
                source_state_current = self._upsert_source_state(
                    connection,
                    target_id=target_id,
                    canonical_job_id=canonical_id,
                    external_job_id=external_id,
                    cycle_id=cycle_id,
                    observed_at=now,
                    grace_attempts=absence_grace_attempts,
                )
                if source_state_current and not canonical_projection_current:
                    # A late observation can establish a new source-specific
                    # active state, but it cannot replace the canonical job's
                    # newer content/version projection.
                    self._recompute_lifecycle(connection, canonical_id, now=now)
                # Publication-quality checks are shadow validation only. The
                # report is persisted with the version so no new quality
                # rule can block import, scraping, enrichment, or publication.
                job["quality_completeness"] = completeness_rules(
                    job=job,
                    company={"company_id": company_id, "name": company_name},
                    source={"target_id": target_id, "source_observation_ids": [observation_id], "external_job_id": external_id},
                    admin={"state": "staged"},
                )
                if canonical_projection_current:
                    self._ensure_version(
                        connection,
                        canonical_id,
                        title=title,
                        description=str(job.get("description_text") or job.get("description") or job.get("full_description") or ""),
                        location=location,
                        # The version column is the verified direct destination;
                        # the source/detail fallback remains in payload_json and
                        # application_destination.user_facing_url.
                        apply_url=str(job.get("application_url") or ""),
                        content_hash=payload_hash,
                        source_observation_id=observation_id,
                        payload={**durable_payload, 'quality_completeness': job['quality_completeness']},
                        now=now,
                        force_new_version=reopened_from_closed,
                    )
                    self._persist_unified_mapping(
                        connection,
                        canonical_job_id=canonical_id,
                        company_id=company_id,
                        source_observation_id=observation_id,
                        execution_id=cycle_id,
                        mapping=job.get("unified_mapping") if isinstance(job.get("unified_mapping"), Mapping) else {},
                        job={**job, **{key: value for key, value in durable_payload.items() if key.startswith('storage_evidence_')}},
                        observed_at=now,
                    )
                    applicant_snapshot = normalize_applicant_snapshot(
                        job,
                        observed_at=now,
                        source_ats=str(job.get("source_ats") or ""),
                        provenance_url=original_url or str(target["provenance_url"] or ""),
                        first_seen_at=now if canonical_was_new else str(
                            connection.execute(
                                "SELECT first_seen_at FROM canonical_jobs WHERE canonical_job_id = ?",
                                (canonical_id,),
                            ).fetchone()["first_seen_at"]
                            or now
                        ),
                        last_verified_at=now,
                    )
                    if applicant_snapshot is not None and applicant_gate["approved"]:
                        self._ensure_applicant_snapshot(
                            connection,
                            canonical_job_id=canonical_id,
                            source_observation_id=observation_id,
                            snapshot=applicant_snapshot,
                            now=now,
                        )
                    elif has_applicant_evidence(job):
                        counts["applicant_snapshots_blocked"] += 1
                counts["observed"] += 1
                for warning_code in job.get("quality_warnings") or []:
                    quality_events.append(
                        {
                            "canonical_job_id": canonical_id,
                            "company_id": company_id,
                            "employer_name": company_name,
                            "connector": str(target["connector"] or ""),
                            "source_token": str(target["source_token"] or ""),
                            "warning_code": str(warning_code),
                            "details": {"external_job_id": external_id},
                        }
                    )

                if canonical_projection_current:
                    self._ensure_company_alias(
                        connection,
                        company_id,
                        str(job.get("company") or ""),
                        source=str(target["target_id"] or ""),
                        now=now,
                    )

            if complete_snapshot and valid_snapshot and closure_permitted:
                missing_rows = connection.execute(
                    """
                    SELECT source_state_id, canonical_job_id, external_job_id,
                           absence_count, grace_attempts, last_checked_at
                    FROM job_source_states
                    WHERE target_id=? AND lifecycle_state IN ('active', 'stale', 'unknown')
                    """,
                    (target_id,),
                ).fetchall()
                affected: set[str] = set()
                for missing in missing_rows:
                    if not _observation_is_newer(now, str(missing["last_checked_at"] or "")):
                        # A late/duplicate completion cannot apply absence to a
                        # source state already checked by a newer scan.
                        continue
                    external_id = str(missing["external_job_id"] or "")
                    if external_id in (all_snapshot_external or seen_source_ids):
                        continue
                    canonical_id = str(missing["canonical_job_id"])
                    absence_count = int(missing["absence_count"] or 0) + 1
                    grace = max(1, int(missing["grace_attempts"] or absence_grace_attempts))
                    lifecycle = "closed" if absence_count >= grace else "stale"
                    connection.execute(
                        """
                        UPDATE job_source_states
                        SET absence_count=?, lifecycle_state=?, last_checked_at=?,
                            last_cycle_id=?, updated_at=?
                        WHERE source_state_id=?
                        """,
                        (absence_count, lifecycle, now, cycle_id, now, str(missing["source_state_id"])),
                    )
                    affected.add(canonical_id)
                    if lifecycle == "closed":
                        counts["closed"] += 1
                for canonical_id in affected:
                    self._recompute_lifecycle(connection, canonical_id, now=now)
            elif not valid_snapshot:
                # A failed or incomplete source check is unknown, not an
                # absence.  Never close a posting from an unhealthy source.
                unknown_rows = connection.execute(
                    """
                    SELECT DISTINCT canonical_job_id, last_checked_at FROM job_source_states
                    WHERE target_id=? AND lifecycle_state IN ('active', 'stale')
                    """,
                    (target_id,),
                ).fetchall()
                for row in unknown_rows:
                    if not _observation_is_newer(now, str(row["last_checked_at"] or "")):
                        continue
                    connection.execute(
                        """
                        UPDATE job_source_states
                        SET lifecycle_state='unknown', last_checked_at=?,
                            last_cycle_id=?, updated_at=?
                        WHERE target_id=? AND canonical_job_id=?
                        """,
                        (now, cycle_id, now, target_id, str(row["canonical_job_id"])),
                    )
                    self._recompute_lifecycle(connection, str(row["canonical_job_id"]), now=now)
            for event in quality_events:
                self._record_quality_event(
                    connection,
                    cycle_id=cycle_id,
                    task_id=task_id,
                    target_id=target_id,
                    **event,
                )
            return {
                **counts,
                "valid_snapshot": bool(valid_snapshot),
                "complete_snapshot": bool(complete_snapshot),
                "closure_safe": bool(closure_permitted),
                "quality_warnings": [item["warning_code"] for item in quality_events],
            }

        return self._run_transaction(ingest)

    @staticmethod
    def _ensure_applicant_snapshot(
        connection,
        *,
        canonical_job_id: str,
        source_observation_id: str,
        snapshot: Mapping[str, Any],
        now: str,
    ) -> None:
        connection.execute(
            """
            INSERT OR IGNORE INTO job_applicant_snapshots (
                snapshot_id, canonical_job_id, source_observation_id, source_ats,
                applicant_count_exact, applicant_count_min, applicant_count_max,
                applicant_count_label, posting_time, first_seen_at, last_verified_at,
                observed_at, apply_method, easy_apply_marker, freshness_status,
                provenance_url, payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"applicant_snapshot_{uuid4().hex}",
                canonical_job_id,
                source_observation_id,
                str(snapshot.get("source_ats") or ""),
                snapshot.get("exact"),
                snapshot.get("min"),
                snapshot.get("max"),
                str(snapshot.get("label") or ""),
                str(snapshot.get("posting_time") or ""),
                str(snapshot.get("first_seen_at") or ""),
                str(snapshot.get("last_verified_at") or ""),
                str(snapshot.get("observed_at") or now),
                str(snapshot.get("apply_method") or ""),
                int(bool(snapshot.get("easy_apply_marker"))),
                str(snapshot.get("freshness_status") or "unknown"),
                str(snapshot.get("provenance_url") or ""),
                _json(snapshot.get("payload") or {}),
                now,
            ),
        )

    def record_attempt(
        self,
        *,
        task_id: str,
        cycle_id: str,
        target_id: str,
        attempt_number: int,
        status: str,
        complete_snapshot: bool,
        valid_snapshot: bool,
        credible_evidence: bool,
        request_count: int,
        credits_actual: int,
        jobs_found: int,
        state_before: str,
        state_after: str,
        reason: str = "",
        error_code: str = "",
        error_message: str = "",
        started_at: str = "",
        completed_at: str = "",
        lease_owner: str = "",
        lease_token: str = "",
        task_attempt_count: int | None = None,
    ) -> None:
        started = str(started_at or utc_now_iso())
        with self._connect() as connection:
            if lease_token:
                self._assert_task_lease_connection(
                    connection,
                    task_id=task_id,
                    lease_owner=lease_owner,
                    lease_token=lease_token,
                    attempt_count=task_attempt_count,
                    now=utc_now_iso(),
                )
            connection.execute(
                """
                INSERT INTO acquisition_target_attempts (
                    attempt_id, task_id, cycle_id, target_id, attempt_number, status,
                    complete_snapshot, valid_snapshot, credible_evidence, request_count,
                    credits_actual, jobs_found, state_before, state_after, reason,
                    error_code, error_message, started_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"acq_attempt_{uuid4().hex}",
                    task_id,
                    cycle_id,
                    target_id,
                    max(1, int(attempt_number)),
                    status,
                    int(complete_snapshot),
                    int(valid_snapshot),
                    int(credible_evidence),
                    max(0, int(request_count)),
                    max(0, int(credits_actual)),
                    max(0, int(jobs_found)),
                    state_before,
                    state_after,
                    reason,
                    error_code,
                    error_message,
                    started,
                    str(completed_at or utc_now_iso()),
                ),
            )

    def complete_task(
        self,
        task_id: str,
        *,
        status: str,
        result: Mapping[str, Any],
        error_code: str = "",
        error_message: str = "",
        lease_owner: str = "",
        lease_token: str = "",
        attempt_count: int | None = None,
    ) -> None:
        now = utc_now_iso()
        with self._connect() as connection:
            where = "task_id = ?"
            where_params: list[Any] = [task_id]
            if lease_owner or lease_token or attempt_count is not None:
                if not lease_owner or not lease_token:
                    raise ValueError("Task fencing requires both lease_owner and lease_token.")
                self._assert_task_lease_connection(
                    connection,
                    task_id=task_id,
                    lease_owner=lease_owner,
                    lease_token=lease_token,
                    attempt_count=attempt_count,
                    now=now,
                )
                where += " AND status='running' AND lease_owner=? AND lease_token=?"
                where_params.extend([lease_owner, lease_token])
                if attempt_count is not None:
                    where += " AND attempt_count=?"
                    where_params.append(int(attempt_count))
            updated = connection.execute(
                f"""
                UPDATE acquisition_tasks
                SET status=?, completed_at=?, complete_snapshot=?, valid_snapshot=?, credible_evidence=?,
                    requests_avoided=?, credits_avoided=?, jobs_observed=?, jobs_new=?, jobs_updated=?,
                    jobs_unchanged=?, jobs_closed=?, jobs_rejected=?, jobs_duplicates=?,
                    jobs_published=COALESCE(?, jobs_published),
                    reconciliation_json=?, quality_warnings_json=?, collection_metadata_json=?,
                    error_code=?, error_message=?, last_error_code=?, last_error_message=?,
                    lease_owner='', lease_token='', lease_expires_at='', updated_at=?
                WHERE {where}
                """,
                (
                    status,
                    now,
                    int(bool(result.get("complete_snapshot"))),
                    int(bool(result.get("valid_snapshot"))),
                    int(bool(result.get("credible_evidence"))),
                    max(0, int(result.get("requests_avoided") or 0)),
                    max(0, int(result.get("credits_avoided") or 0)),
                    max(0, int(result.get("observed") or 0)),
                    max(0, int(result.get("new") or 0)),
                    max(0, int(result.get("updated") or 0)),
                    max(0, int(result.get("unchanged") or 0)),
                    max(0, int(result.get("closed") or 0)),
                    max(0, int(result.get("rejected") or 0)),
                    max(0, int(result.get("duplicates") or 0)),
                    (max(0, int(result.get("jobs_published") or 0)) if "jobs_published" in result else None),
                    _json(result.get("reconciliation") or {}),
                    _json(list(result.get("quality_warnings") or [])),
                    _json({
                        key: result.get(key)
                        for key in (
                            "retrieval_mode", "requested_job_limit", "effective_job_limit",
                            "safety_ceiling", "pagination_complete", "complete_snapshot",
                            "closure_safe", "completeness_state", "stop_reason",
                            "observed_count", "accepted_count", "rejected_count",
                        )
                        if key in result
                    }),
                    error_code,
                    error_message,
                    error_code,
                    error_message,
                    now,
                    *where_params,
                ),
            )
            if (lease_owner or lease_token or attempt_count is not None) and updated.rowcount != 1:
                raise AcquisitionLeaseLostError(f"Acquisition task lease lost: {task_id}")

    def complete_cycle(
        self,
        cycle_id: str,
        *,
        status: str,
        error_code: str = "",
        error_message: str = "",
        publication_id: str = "",
        lease_owner: str = "",
        lease_token: str = "",
    ) -> None:
        now = utc_now_iso()
        with self._connect() as connection:
            where = "cycle_id=?"
            where_params: list[Any] = [cycle_id]
            if lease_owner or lease_token:
                if not lease_owner or not lease_token:
                    raise ValueError("Cycle fencing requires both lease_owner and lease_token.")
                self._assert_cycle_lease_connection(
                    connection,
                    cycle_id=cycle_id,
                    lease_owner=lease_owner,
                    lease_token=lease_token,
                    now=now,
                )
                where += " AND status='running' AND lease_owner=? AND lease_token=?"
                where_params.extend([lease_owner, lease_token])
            updated = connection.execute(
                f"""
                UPDATE acquisition_cycles
                SET status=?, lease_owner='', lease_token='', lease_expires_at='', completed_at=?,
                    publication_id=?, error_code=?, error_message=?,
                    jobs_observed=(SELECT COALESCE(SUM(jobs_observed),0) FROM acquisition_tasks WHERE cycle_id=?),
                    jobs_new=(SELECT COALESCE(SUM(jobs_new),0) FROM acquisition_tasks WHERE cycle_id=?),
                    jobs_updated=(SELECT COALESCE(SUM(jobs_updated),0) FROM acquisition_tasks WHERE cycle_id=?),
                    jobs_unchanged=(SELECT COALESCE(SUM(jobs_unchanged),0) FROM acquisition_tasks WHERE cycle_id=?),
                    jobs_closed=(SELECT COALESCE(SUM(jobs_closed),0) FROM acquisition_tasks WHERE cycle_id=?),
                    jobs_rejected=(SELECT COALESCE(SUM(jobs_rejected),0) FROM acquisition_tasks WHERE cycle_id=?),
                    jobs_duplicates=(SELECT COALESCE(SUM(jobs_duplicates),0) FROM acquisition_tasks WHERE cycle_id=?),
                    updated_at=?
                WHERE {where}
                """,
                (
                    status,
                    now,
                    publication_id,
                    error_code,
                    error_message,
                    cycle_id,
                    cycle_id,
                    cycle_id,
                    cycle_id,
                    cycle_id,
                    cycle_id,
                    cycle_id,
                    now,
                    *where_params,
                ),
            )
            if (lease_owner or lease_token) and updated.rowcount != 1:
                raise AcquisitionLeaseLostError(f"Acquisition cycle lease lost: {cycle_id}")

    def require_publisher_checkpoint_table(self) -> None:
        """Fail fast when the migration-registry checkpoint table is absent.

        The ``acquisition_publisher_checkpoints`` schema is owned by migration
        ``061_acquisition_publisher_checkpoints``. The store never creates it
        ad hoc; callers get an explicit error instead of silent schema creation.
        """

        with self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='acquisition_publisher_checkpoints'"
            ).fetchone()
        if row is None:
            raise RuntimeError(
                "acquisition_publisher_checkpoints is missing; run the migration registry "
                "(061_acquisition_publisher_checkpoints) before publishing producer states."
            )

    def publisher_checkpoint(self, source: str) -> dict[str, Any]:
        """Return the durable publisher checkpoint for one producer source."""

        normalized_source = str(source or "").strip()
        with self._connect() as connection:
            row = connection.execute(
                "SELECT source,source_rowid,source_watermark,bootstrap_complete,"
                "last_cycle_id,last_publication_id,updated_at "
                "FROM acquisition_publisher_checkpoints WHERE source=?",
                (normalized_source,),
            ).fetchone()
        if row is None:
            return {
                "source": normalized_source,
                "source_rowid": 0,
                "source_watermark": "",
                "bootstrap_complete": False,
                "last_cycle_id": "",
                "last_publication_id": "",
                "updated_at": "",
            }
        return {
            "source": str(row["source"] or ""),
            "source_rowid": int(row["source_rowid"] or 0),
            "source_watermark": str(row["source_watermark"] or ""),
            "bootstrap_complete": bool(int(row["bootstrap_complete"] or 0)),
            "last_cycle_id": str(row["last_cycle_id"] or ""),
            "last_publication_id": str(row["last_publication_id"] or ""),
            "updated_at": str(row["updated_at"] or ""),
        }

    def save_publisher_checkpoint(
        self,
        checkpoint: Mapping[str, Any],
        *,
        cycle_id: str,
        publication_id: str,
    ) -> None:
        """Upsert one publisher checkpoint row; the caller owns retry semantics."""

        source = str(checkpoint.get("source") or "").strip()
        if not source:
            raise ValueError("Publisher checkpoint requires a non-empty source.")
        values = (
            source,
            int(checkpoint.get("source_rowid") or 0),
            str(checkpoint.get("source_watermark") or ""),
            int(bool(checkpoint.get("bootstrap_complete"))),
            str(cycle_id),
            str(publication_id),
            utc_now_iso(),
        )
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO acquisition_publisher_checkpoints(
                    source,source_rowid,source_watermark,bootstrap_complete,
                    last_cycle_id,last_publication_id,updated_at
                ) VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(source) DO UPDATE SET
                    source_rowid=excluded.source_rowid,
                    source_watermark=excluded.source_watermark,
                    bootstrap_complete=excluded.bootstrap_complete,
                    last_cycle_id=excluded.last_cycle_id,
                    last_publication_id=excluded.last_publication_id,
                    updated_at=excluded.updated_at
                """,
                values,
            )

    def _focus_publication_intelligence(self, candidate_rows):
        from backend.acquisition.employer_focus import is_focus, payload_for
        rows = [_dict_row(row) if hasattr(row, 'keys') else dict(row) for row in candidate_rows]
        # Focus readiness plus the owner's global mandatory-experience ceiling.
        versions = [str(row.get('current_version_id') or '') for row in rows if row.get('current_version_id')]
        if not versions:
            return {}
        with self._connect() as connection:
            intelligence = self._fetch_read_rows(connection, '''SELECT v.version_id,v.content_hash,
                f.content_hash AS filters_hash,d.content_hash AS description_hash,
                f.filters_json,q.state AS enrichment_state,d.summary_json
                FROM job_posting_versions v
                LEFT JOIN job_filter_intelligence f ON f.version_id=v.version_id
                LEFT JOIN job_description_intelligence d ON d.version_id=v.version_id
                LEFT JOIN job_enrichment_queue q ON q.version_id=v.version_id
                WHERE v.version_id IN (SELECT value FROM json_each(?))''', (json.dumps(versions),))
            return {str(r['version_id']): dict(r) for r in intelligence}

    @staticmethod
    def _publication_rows_with_completeness(
        candidate_rows: Iterable[Mapping[str, Any]],
        *,
        policy,
        validate_completeness: bool = True,
        focus_intelligence: Mapping[str, Any] | None = None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Return the thin snapshot and durable rejection details.

        Public snapshots always validate the record-completeness contract.
        Staging snapshots may intentionally retain raw candidates for review;
        they are not eligible to move the public head.
        """
        snapshot: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        from backend.application.employer_acquisition_policy import excluded_company_ids
        excluded = excluded_company_ids()
        from backend.acquisition.title_collar import classify_title
        from backend.acquisition.job_role_policy import title_matches, exceeds_experience_limit
        from backend.acquisition.employer_focus import is_focus, payload_for, scope_reason, publication_reason
        candidate_rows = [_dict_row(row) if hasattr(row, 'keys') else dict(row) for row in candidate_rows]
        focus_intelligence = focus_intelligence or {}
        for raw_row in candidate_rows:
            row = _dict_row(raw_row) if hasattr(raw_row, "keys") else dict(raw_row)
            from backend.acquisition.listing_visibility import publication_visibility_reason
            visibility_reason = publication_visibility_reason(payload_for(row))
            if visibility_reason:
                rejected.append({'canonical_job_id':str(row.get('canonical_job_id') or ''),
                    'external_job_id':str(row.get('source_job_id') or ''), 'title':str(row.get('title') or ''),
                    'target_id':str(row.get('source_target_id') or 'publication'), 'task_id':'publication',
                    'status':'rejected', 'reasons':[{'code':visibility_reason,'fields':['is_listed']}]})
                continue
            focus = is_focus(payload_for(row))
            saved = focus_intelligence.get(str(row.get('current_version_id') or ''), {})
            filters = _decode(saved.get('filters_json'), {})
            from backend.repositories.catalog_experience_ceiling import over_limit,REASON
            if saved.get('filters_hash') == saved.get('content_hash') and over_limit(filters):
                rejected.append({'canonical_job_id':str(row.get('canonical_job_id') or ''),
                    'external_job_id':str(row.get('source_job_id') or ''),'title':str(row.get('title') or ''),
                    'target_id':'publication','task_id':'publication','status':'rejected',
                    'reasons':[{'code':REASON,'fields':['required_experience_years']}]})
                continue
            if focus:
                reason = scope_reason(row)
                saved = focus_intelligence.get(str(row.get('current_version_id') or ''), {})
                filters = _decode(saved.get('filters_json'), {})
                if not reason:
                    summary = _decode(saved.get('summary_json'), {})
                    reason = publication_reason(filters,
                        filters_hash=str(saved.get('filters_hash') or ''),
                        description_hash=str(saved.get('description_hash') or ''),
                        content_hash=str(saved.get('content_hash') or ''),
                        description_ready=(saved.get('enrichment_state') == 'completed'
                                           and isinstance(summary, Mapping) and bool(summary)
                                           and summary.get('output_language') == 'en'))
                if reason:
                    rejected.append({'canonical_job_id': str(row.get('canonical_job_id') or ''),
                        'external_job_id': str(row.get('source_job_id') or ''), 'title': str(row.get('title') or ''),
                        'target_id': 'publication', 'task_id': 'publication',
                        'reasons': [{'code': reason, 'fields': ['employer_focus']}], 'status': 'rejected'})
                    continue
            if not focus and (not title_matches(row.get("title")) or exceeds_experience_limit(row.get("version_description"))):
                rejected.append({"canonical_job_id": str(row.get("canonical_job_id") or ""), "external_job_id": str(row.get("source_job_id") or ""), "title": str(row.get("title") or ""), "target_id": "publication", "task_id": "publication", "reasons": [{"code": "owner_role_policy_excluded", "fields": ["title"]}], "status": "rejected"})
                continue
            if classify_title(row.get("title")) == "blue":
                rejected.append({
                    "canonical_job_id": str(row.get("canonical_job_id") or ""),
                    "external_job_id": str(row.get("source_job_id") or ""),
                    "title": str(row.get("title") or ""),
                    "target_id": str(row.get("source_target_id") or "publication"),
                    "task_id": str(row.get("source_task_id") or "publication"),
                    "reasons": [{"code": "owner_blue_collar_job", "fields": ["title"]}],
                    "status": "rejected",
                })
                continue
            if str(row.get("company_id") or "") in excluded:
                rejected.append({
                    "canonical_job_id": str(row.get("canonical_job_id") or ""),
                    "external_job_id": str(row.get("source_job_id") or ""),
                    "title": str(row.get("title") or ""),
                    "target_id": str(row.get("source_target_id") or "publication"),
                    "task_id": str(row.get("source_task_id") or "publication"),
                    "reasons": [{"code": "owner_excluded_employer", "fields": ["canonical_company_id"]}],
                    "status": "rejected",
                })
                continue
            payload = _decode(row.get("version_payload_json"), {})
            payload = dict(payload) if isinstance(payload, Mapping) else {}
            record = {
                **payload,
                "canonical_job_id": str(row.get("canonical_job_id") or ""),
                "canonical_company_id": str(row.get("company_id") or ""),
                "company": str(row.get("company") or ""),
                "title": str(row.get("title") or ""),
                "location": str(row.get("version_location") or row.get("location") or ""),
                "location_raw": str(row.get("version_location") or row.get("location") or ""),
                "description": str(row.get("version_description") or ""),
                "description_text": str(row.get("version_description") or ""),
                "full_description": str(row.get("version_description") or ""),
                "apply_url": str(row.get("apply_url") or ""),
                "application_url": str(row.get("apply_url") or ""),
                "source_job_id": str(row.get("source_job_id") or ""),
                "source": str(row.get("source_ats") or ""),
                "source_ats": str(row.get("source_ats") or ""),
                "observed_at": str(row.get("observation_observed_at") or ""),
                "last_seen_at": str(row.get("last_seen_at") or ""),
                "first_seen_at": str(row.get("first_seen_at") or ""),
                "last_verified_at": str(row.get("last_verified_at") or ""),
                "lifecycle_state": str(row.get("lifecycle_state") or ""),
                "canonical_url": str(row.get("canonical_url") or ""),
            }
            from backend.acquisition.job_lifecycle import exclusion_reason
            age_reason = exclusion_reason(record)
            if age_reason:
                rejected.append({
                    'canonical_job_id': record['canonical_job_id'],
                    'external_job_id': record['source_job_id'], 'title': record['title'],
                    'target_id': str(row.get('source_target_id') or 'publication'),
                    'task_id': str(row.get('source_task_id') or 'publication'),
                    'reasons': [{'code': age_reason, 'fields': ['posted_at','first_seen_at']}],
                    'status': 'stale_or_closed',
                })
                continue
            if employer_page_needs_verification(record) or is_navigation_title(record):
                non_job_reason = generic_employer_non_job_reason(record)
                if non_job_reason:
                    rejected.append({
                        "canonical_job_id": record["canonical_job_id"],
                        "external_job_id": record["source_job_id"],
                        "title": record["title"],
                        "target_id": str(row.get("source_target_id") or "publication"),
                        "task_id": str(row.get("source_task_id") or "publication"),
                        "reasons": [{"code": non_job_reason, "fields": ["title", "canonical_url"]}],
                        "status": "rejected",
                    })
                    continue
            if validate_completeness:
                result = validate_job_for_publication(
                    record,
                    company_registry={str(row.get("company_id") or "")},
                    require_application_destination=policy.missing_apply_is_blocker,
                )
                if not result.publishable:
                    rejected.append(
                        {
                            "canonical_job_id": record["canonical_job_id"],
                            "external_job_id": record["source_job_id"],
                            "title": record["title"],
                            "target_id": str(row.get("source_target_id") or "publication"),
                            "task_id": str(row.get("source_task_id") or "publication"),
                            "reasons": [reason.to_dict() for reason in result.reasons],
                            "status": result.status,
                        }
                    )
                    if policy.completeness_mode == "blocking":
                        continue
            snapshot.append(
                {
                    "canonical_job_id": record["canonical_job_id"],
                    "company": record["company"],
                    "title": record["title"],
                    "location": record["location"],
                    "canonical_url": str(row.get("canonical_url") or ""),
                    "apply_url": record["apply_url"],
                    "lifecycle_state": record["lifecycle_state"],
                    "current_version_id": str(row.get("current_version_id") or ""),
                }
            )
        return snapshot, rejected

    @staticmethod
    def _persist_publication_rejections(
        connection,
        *,
        cycle_id: str,
        rejected_rows: Iterable[Mapping[str, Any]],
    ) -> None:
        parameters: list[tuple[Any, ...]] = []
        for item in rejected_rows:
            reasons = item.get("reasons") if isinstance(item.get("reasons"), list) else []
            for reason in reasons:
                reason_code = str((reason or {}).get("code") or "unknown_rejection") if isinstance(reason, Mapping) else "unknown_rejection"
                external_job_id = str(item.get("external_job_id") or "")
                title = str(item.get("title") or "")
                # A new acquisition cycle does not require another copy of the
                # same current rejection. Last seen/cycle are refreshed below.
                target_id = str(item.get('target_id') or 'publication')
                identity = str(item.get('canonical_job_id') or external_job_id or item.get('title') or '')
                request_id = f"publication-current:{target_id}:{identity}"
                rejection_key = f"{target_id}:{identity}:{reason_code}"
                rejection_id = f"acq_rejection_{hashlib.sha256(rejection_key.encode('utf-8')).hexdigest()[:32]}"
                parameters.append(
                    (
                        rejection_id,
                        request_id,
                        cycle_id,
                        str(item.get("task_id") or "publication"),
                        str(item.get("target_id") or "publication"),
                        external_job_id,
                        title,
                        reason_code,
                        utc_now_iso(),
                        _json({
                            "canonical_job_id": str(item.get("canonical_job_id") or ""),
                            "status": str(item.get("status") or ""),
                            "reason": dict(reason) if isinstance(reason, Mapping) else {},
                            "source": "publication_completeness_gate",
                        }),
                    )
                )
        for offset in range(0, len(parameters), 100):
            batch = parameters[offset : offset + 100]
            values = ",".join("(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)" for _ in batch)
            connection.execute(
                f"""
                INSERT INTO acquisition_job_rejections (
                    rejection_id, request_id, cycle_id, task_id, target_id,
                    external_job_id, title, reason_code, observed_at, detail_json
                ) VALUES {values}
                ON CONFLICT(rejection_id) DO UPDATE SET
                    cycle_id=excluded.cycle_id, task_id=excluded.task_id,
                    title=excluded.title, external_job_id=excluded.external_job_id,
                    observed_at=excluded.observed_at,
                    detail_json=excluded.detail_json
                """,
                tuple(value for row in batch for value in row),
            )

    def _prepare_publication_snapshot(
        self,
        *,
        cycle_id: str,
        target_scope: str,
        target_scope_params: tuple[Any, ...],
        policy,
        page_size: int = 400,
        include_previous: bool = True,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Read and validate publication candidates in bounded remote pages.

        The final head change still happens in one short transaction. Keeping
        the large catalog read outside that transaction prevents a transient
        libSQL stream expiry from replaying every candidate and scope write.
        Producer locks keep the source projection stable while the final head
        compare-and-swap protects against concurrent publication changes.
        """

        snapshot: list[dict[str, Any]] = []
        rejected_rows: list[dict[str, Any]] = []
        after_canonical_job_id = ""
        bounded_page_size = max(1, min(500, int(page_size)))
        previous_scope = (
            "OR EXISTS (SELECT 1 FROM acquisition_publication_jobs previous_jobs "
            "WHERE previous_jobs.canonical_job_id = j.canonical_job_id "
            "AND previous_jobs.publication_id = "
            "(SELECT publication_id FROM acquisition_publication_head WHERE head_id=1))"
            if include_previous else ""
        )
        changed_join = (
            "JOIN (SELECT DISTINCT o.canonical_job_id FROM job_source_cycle_observations o "
            f"WHERE {target_scope} AND o.cycle_id=?) batch_jobs "
            "ON batch_jobs.canonical_job_id=j.canonical_job_id"
            if not include_previous else ""
        )
        candidate_scope = (
            "AND (EXISTS (SELECT 1 FROM job_source_cycle_observations o "
            "WHERE o.canonical_job_id=j.canonical_job_id "
            f"AND {target_scope} AND o.cycle_id=?) {previous_scope})"
            if include_previous else ""
        )
        query_parameters = (
            (*target_scope_params, cycle_id) if not include_previous else ()
        )
        while True:
            with self._connect() as connection:
                candidate_rows = self._fetch_read_rows(
                    connection,
                    f"""
                    SELECT DISTINCT j.canonical_job_id, j.company_id, c.canonical_name AS company,
                                    j.title, j.location, j.canonical_url,
                                    COALESCE(v.apply_url, '') AS apply_url,
                                    j.lifecycle_state, j.first_seen_at, j.last_seen_at,
                                    j.last_verified_at, j.current_version_id,
                                    COALESCE(v.description, '') AS version_description,
                                    COALESCE(v.location, '') AS version_location,
                                    {_publication_payload_sql()} AS version_payload_json,
                                    latest_o.external_job_id AS source_job_id,
                                    latest_o.source_ats AS source_ats,
                                    COALESCE((SELECT p.observed_at FROM job_source_observation_presence p
                                        WHERE p.observation_id=latest_o.observation_id ORDER BY p.observed_at DESC LIMIT 1),
                                        latest_o.observed_at) AS observation_observed_at,
                                    latest_o.target_id AS source_target_id,
                                    COALESCE((SELECT p.task_id FROM job_source_observation_presence p
                                        WHERE p.observation_id=latest_o.observation_id ORDER BY p.observed_at DESC LIMIT 1),
                                        latest_o.task_id) AS source_task_id
                    FROM canonical_jobs j
                    {changed_join}
                    JOIN canonical_companies c ON c.company_id = j.company_id
                    LEFT JOIN job_posting_versions v ON v.version_id = j.current_version_id
                    LEFT JOIN job_source_observations latest_o ON latest_o.observation_id = (
                        SELECT o.observation_id FROM job_source_cycle_observations o
                        WHERE o.canonical_job_id = j.canonical_job_id
                        ORDER BY o.observed_at DESC, o.observation_id DESC LIMIT 1
                    )
                    WHERE j.canonical_job_id > ?
                      AND j.lifecycle_state != 'closed'
                      {candidate_scope}
                    ORDER BY j.canonical_job_id
                    LIMIT ?
                    """,
                    (
                        *query_parameters,
                        after_canonical_job_id,
                        *((*target_scope_params, cycle_id) if include_previous else ()),
                        bounded_page_size,
                    ),
                )
            page_snapshot, page_rejected = self._publication_rows_with_completeness(
                candidate_rows,
                policy=policy,
                focus_intelligence=self._focus_publication_intelligence(candidate_rows),
            )
            snapshot.extend(page_snapshot)
            rejected_rows.extend(page_rejected)
            if not candidate_rows or len(candidate_rows) < bounded_page_size:
                break
            after_canonical_job_id = str(candidate_rows[-1]["canonical_job_id"])
        snapshot.sort(key=lambda row: (str(row.get("title") or ""), str(row.get("canonical_job_id") or "")))
        return snapshot, rejected_rows

    def publish_valid_snapshot(
        self,
        *,
        cycle_id: str,
        valid_target_ids: Iterable[str],
        valid_until: str = "",
        origin: str = "scheduled",
        created_by: str = "system",
        scheduled_run_id: str = "",
        policy_version: str = DEFAULT_PUBLICATION_POLICY_VERSION,
        lease_owner: str = "",
        lease_token: str = "",
        batch_key: str = "",
    ) -> str:
        target_ids = tuple(str(item) for item in valid_target_ids if str(item).strip())
        if not target_ids:
            return ""
        now = utc_now_iso()
        publication_id = f"acq_publication_{uuid4().hex}"
        # Incremental batches advance one publication per cycle. Reusing its
        # membership avoids copying the entire catalog after every batch.
        publication_cycle_id = cycle_id
        normalized_origin = _publication_origin(origin, default="scheduled")
        policy = get_publication_policy(policy_version)
        normalized_created_by = str(created_by or "system").strip()
        normalized_scheduled_run_id = str(
            scheduled_run_id or (cycle_id if normalized_origin == "scheduled" else "")
        ).strip()

        scope_id = ""
        if len(target_ids) > 500:
            scope_id = f"publication_candidate:{cycle_id}"

            def replace_scope(connection):
                connection.execute(
                    "DELETE FROM acquisition_publication_target_scope WHERE scope_id=?",
                    (scope_id,),
                )
                _insert_publication_target_scope_batched(
                    connection,
                    scope_id=scope_id,
                    target_ids=target_ids,
                )

            self._run_transaction(replace_scope)
            target_scope = (
                "EXISTS (SELECT 1 FROM acquisition_publication_target_scope pts "
                "WHERE pts.scope_id=? AND pts.target_id=o.target_id)"
            )
            target_scope_params: tuple[Any, ...] = (scope_id,)
        else:
            placeholders = ",".join("?" for _ in target_ids)
            target_scope = f"o.target_id IN ({placeholders})"
            target_scope_params = target_ids
        previous_head_id = ""
        previous_snapshot: list[dict[str, Any]] = []
        changed_job_ids: set[str] = set()
        if batch_key:
            with self._connect() as connection:
                head = connection.execute(
                    "SELECT h.publication_id, p.cycle_id FROM acquisition_publication_head h "
                    "JOIN acquisition_publications p ON p.publication_id=h.publication_id WHERE h.head_id=1"
                ).fetchone()
                previous_head_id = str(head["publication_id"] or "") if head else ""
                # A recovery/quality publication can supersede this cycle's
                # snapshot. Resume from the current head in a new generation;
                # never revive the old snapshot or overwrite recovery decisions.
                if head:
                    head_cycle = str(head["cycle_id"] or "")
                    resume_prefix = cycle_id + ":resume:"
                    if head_cycle.startswith(resume_prefix):
                        publication_cycle_id = head_cycle
                    elif head_cycle != cycle_id:
                        prior_cycle = connection.execute(
                            "SELECT publication_id FROM acquisition_publications WHERE cycle_id=?",
                            (cycle_id,),
                        ).fetchone()
                        if prior_cycle:
                            publication_cycle_id = resume_prefix + previous_head_id
                if previous_head_id:
                    previous = connection.execute(
                        "SELECT snapshot_json FROM acquisition_publications WHERE publication_id=?",
                        (previous_head_id,),
                    ).fetchone()
                    decoded = _decode(previous["snapshot_json"], []) if previous else []
                    previous_snapshot = [dict(item) for item in decoded if isinstance(item, Mapping)]
                changed_rows = connection.execute(
                    f"SELECT DISTINCT o.canonical_job_id FROM job_source_cycle_observations o "
                    f"WHERE o.cycle_id=? AND {target_scope}",
                    (cycle_id, *target_scope_params),
                ).fetchall()
                changed_job_ids = {str(row["canonical_job_id"]) for row in changed_rows}
                for offset in range(0, len(target_ids), 400):
                    batch = target_ids[offset:offset + 400]
                    placeholders = ",".join("?" for _ in batch)
                    state_rows = connection.execute(
                        f"SELECT DISTINCT j.canonical_job_id FROM job_source_states s "
                        f"JOIN canonical_jobs j ON j.canonical_job_id=s.canonical_job_id "
                        f"WHERE s.target_id IN ({placeholders}) AND j.lifecycle_state='closed'",
                        batch,
                    ).fetchall()
                    changed_job_ids.update(str(row["canonical_job_id"]) for row in state_rows)
        try:
            changed_snapshot, rejected_rows = self._prepare_publication_snapshot(
                cycle_id=cycle_id,
                target_scope=target_scope,
                target_scope_params=target_scope_params,
                policy=policy,
                include_previous=not bool(batch_key),
            )
        finally:
            if scope_id:
                self._run_transaction(
                    lambda connection: connection.execute(
                        "DELETE FROM acquisition_publication_target_scope WHERE scope_id=?",
                        (scope_id,),
                    )
                )

        if batch_key:
            by_id = {
                str(row["canonical_job_id"]): row for row in previous_snapshot
                if str(row.get("canonical_job_id") or "") not in changed_job_ids
            }
            by_id.update({str(row["canonical_job_id"]): row for row in changed_snapshot})
            snapshot = sorted(by_id.values(), key=lambda row: (str(row.get("title") or ""), str(row.get("canonical_job_id") or "")))
            if snapshot == previous_snapshot:
                return previous_head_id
        else:
            snapshot = changed_snapshot

        def publish(connection):
            if lease_token:
                self._assert_cycle_lease_connection(
                    connection,
                    cycle_id=cycle_id,
                    lease_owner=lease_owner,
                    lease_token=lease_token,
                    now=now,
                )
            existing = connection.execute(
                "SELECT publication_id FROM acquisition_publications WHERE cycle_id = ? LIMIT 1",
                (publication_cycle_id,),
            ).fetchone()
            if existing is not None:
                existing_id = str(existing["publication_id"])
                if batch_key:
                    if existing_id != previous_head_id:
                        raise StalePublicationHeadError("Publication head changed during batch preparation.")
                    old_ids = {str(row["canonical_job_id"]) for row in previous_snapshot}
                    new_ids = {str(row["canonical_job_id"]) for row in snapshot}
                    _assert_publication_size_is_safe(
                        connection,
                        previous_publication_id=existing_id,
                        next_count=len(snapshot),
                    )
                    preflight = self._build_publication_preflight(
                        connection,
                        previous_publication_id=existing_id,
                        next_snapshot=snapshot,
                        cycle_id=cycle_id,
                        policy_version=policy.version,
                    )
                    self._persist_publication_rejections(connection, cycle_id=cycle_id, rejected_rows=rejected_rows)
                    for job_id in sorted(old_ids - new_ids):
                        connection.execute(
                            "DELETE FROM acquisition_publication_jobs WHERE publication_id=? AND canonical_job_id=?",
                            (existing_id, job_id),
                        )
                    _insert_publication_jobs_batched(
                        connection,
                        publication_id=existing_id,
                        canonical_job_ids=sorted(new_ids - old_ids),
                    )
                    connection.execute(
                        """UPDATE acquisition_publications SET snapshot_json=(
                            SELECT json_group_array(json(value)) FROM (
                                SELECT value FROM (
                                    SELECT value FROM json_each(acquisition_publications.snapshot_json)
                                    WHERE json_extract(value,'$.canonical_job_id') NOT IN (SELECT value FROM json_each(?))
                                    UNION ALL SELECT value FROM json_each(?))
                                ORDER BY json_extract(value,'$.title'),json_extract(value,'$.canonical_job_id')
                            )),published_at=?,valid_until=?,preflight_json=?,policy_version=? WHERE publication_id=?""",
                        (_json(sorted(changed_job_ids)),_json(changed_snapshot),now,str(valid_until or ""),_json(preflight),policy.version,existing_id),
                    )
                    changed = connection.execute(
                        "UPDATE acquisition_publication_head SET updated_at=? WHERE head_id=1 AND publication_id=?",
                        (now, existing_id),
                    ).rowcount
                    if changed != 1:
                        raise StalePublicationHeadError("Publication head changed during batch publication.")
                    self._record_publication_audit(
                        connection,
                        publication_id=existing_id,
                        event_type="publication_updated",
                        actor_user_id=normalized_created_by,
                        previous_publication_id=existing_id,
                        payload={"added": len(new_ids - old_ids), "removed": len(old_ids - new_ids)},
                        created_at=now,
                    )
                    affected_target_ids = set(target_ids)
                    if changed_job_ids:
                        affected_target_ids.update(
                            str(row["target_id"])
                            for row in connection.execute(
                                "SELECT DISTINCT target_id FROM job_source_observations "
                                "WHERE cycle_id=? AND canonical_job_id IN "
                                "(SELECT CAST(value AS TEXT) FROM json_each(?))",
                                (cycle_id, _json(sorted(changed_job_ids))),
                            ).fetchall()
                        )
                    _update_publication_task_counts_batched(
                        connection,
                        publication_id=existing_id,
                        cycle_id=cycle_id,
                        now=now,
                        target_ids=affected_target_ids,
                    )
                    connection.execute(
                        "UPDATE acquisition_cycles SET jobs_published=?, publication_id=?, updated_at=? WHERE cycle_id=?",
                        (len(snapshot), existing_id, now, cycle_id),
                    )
                    return existing_id
                published_count = connection.execute(
                    "SELECT COUNT(*) AS count FROM acquisition_publication_jobs WHERE publication_id = ?",
                    (existing_id,),
                ).fetchone()["count"]
                current = connection.execute(
                    "SELECT publication_id FROM acquisition_publication_head WHERE head_id=1"
                ).fetchone()
                if current is None or str(current["publication_id"] or "") == existing_id:
                    connection.execute(
                        """
                        INSERT INTO acquisition_publication_head (head_id, publication_id, updated_at)
                        VALUES (1, ?, ?)
                        ON CONFLICT(head_id) DO UPDATE SET publication_id=excluded.publication_id, updated_at=excluded.updated_at
                        """,
                        (existing_id, now),
                    )
                connection.execute(
                    "UPDATE acquisition_cycles SET jobs_published = ?, publication_id = ?, updated_at = ? WHERE cycle_id = ?",
                    (int(published_count or 0), existing_id, now, cycle_id),
                )
                return existing_id
            self._persist_publication_rejections(connection, cycle_id=cycle_id, rejected_rows=rejected_rows)
            previous = connection.execute(
                "SELECT publication_id FROM acquisition_publication_head WHERE head_id=1"
            ).fetchone()
            previous_publication_id = str(previous["publication_id"] or "") if previous is not None else ""
            if batch_key and previous_publication_id != previous_head_id:
                raise StalePublicationHeadError("Publication head changed during batch preparation.")
            _assert_publication_size_is_safe(
                connection,
                previous_publication_id=previous_publication_id,
                next_count=len(snapshot),
            )
            preflight = self._build_publication_preflight(
                connection,
                previous_publication_id=previous_publication_id,
                next_snapshot=snapshot,
                cycle_id=cycle_id,
                policy_version=policy.version,
            )
            connection.execute(
                """
                INSERT INTO acquisition_publications (
                    publication_id, cycle_id, status, snapshot_json, published_at, valid_until,
                    previous_publication_id, origin, created_by, scheduled_run_id,
                    preflight_json, policy_version
                ) VALUES (?, ?, 'valid', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    publication_id, publication_cycle_id, _json(snapshot), now, str(valid_until or ""),
                    previous_publication_id, normalized_origin, normalized_created_by,
                    normalized_scheduled_run_id, _json(preflight), policy.version,
                ),
            )
            if batch_key and previous_publication_id:
                connection.execute(
                    "INSERT INTO acquisition_publication_jobs (publication_id, canonical_job_id) "
                    "SELECT ?, canonical_job_id FROM acquisition_publication_jobs "
                    "WHERE publication_id=? AND canonical_job_id NOT IN "
                    "(SELECT CAST(value AS TEXT) FROM json_each(?))",
                    (publication_id, previous_publication_id, _json(sorted(changed_job_ids))),
                )
                _insert_publication_jobs_batched(
                    connection,
                    publication_id=publication_id,
                    canonical_job_ids=(str(row["canonical_job_id"]) for row in changed_snapshot),
                )
            else:
                _insert_publication_jobs_batched(
                    connection,
                    publication_id=publication_id,
                    canonical_job_ids=(str(row["canonical_job_id"]) for row in snapshot),
                    batch_size=5000,
                )
            if previous_publication_id:
                changed = connection.execute(
                    """
                    UPDATE acquisition_publication_head
                    SET publication_id=?, updated_at=?
                    WHERE head_id=1 AND publication_id=?
                    """,
                    (publication_id, now, previous_publication_id),
                ).rowcount
                if changed != 1:
                    raise StalePublicationHeadError("Publication head changed during publication.")
            else:
                inserted = connection.execute(
                    """
                    INSERT INTO acquisition_publication_head (head_id, publication_id, updated_at)
                    VALUES (1, ?, ?)
                    ON CONFLICT(head_id) DO NOTHING
                    """,
                    (publication_id, now),
                ).rowcount
                if inserted != 1:
                    raise StalePublicationHeadError("Publication head changed during publication.")
            self._record_publication_audit(
                connection,
                publication_id=publication_id,
                event_type="publication_created",
                actor_user_id=normalized_created_by,
                previous_publication_id=previous_publication_id,
                payload={"origin": normalized_origin, "policy_version": policy.version},
                created_at=now,
            )
            connection.execute(
                "UPDATE acquisition_cycles SET jobs_published = ?, publication_id = ?, updated_at = ? WHERE cycle_id = ?",
                (len(snapshot), publication_id, now, cycle_id),
            )
            _update_publication_task_counts_batched(
                connection,
                publication_id=publication_id,
                cycle_id=cycle_id,
                now=now,
                target_ids=target_ids if batch_key else None,
            )
            return publication_id

        return self._run_transaction(publish)

    def publish_pending_catalog_jobs(self, *, batch_size: int = 200, policy_version: str = DEFAULT_PUBLICATION_POLICY_VERSION):
        from backend.repositories.catalog_publication_recovery import publish_pending
        return publish_pending(self, batch_size=batch_size, policy_version=policy_version)

    def publish_existing_catalog_snapshot(
        self,
        *,
        valid_until: str = "",
        origin: str = "system",
        created_by: str = "system",
        scheduled_run_id: str = "",
        policy_version: str = DEFAULT_PUBLICATION_POLICY_VERSION,
        batch_size: int = 1000,
        dry_run: bool = False,
        validate_completeness: bool = True,
    ) -> str | dict[str, Any]:
        """Publish the currently stored active catalog after a fresh gate check.

        This is an explicit recovery path for a catalog whose source delivery
        cycle was interrupted after durable canonical rows were written. It
        never imports or infers data: it only selects existing active jobs and
        applies the same publication completeness policy used by scheduled
        delivery before moving the public head.
        """

        now = utc_now_iso()
        publication_id = f"acq_republish_{uuid4().hex}"
        cycle_id = f"republish_{uuid4().hex}"
        normalized_origin = _publication_origin(origin, default="system")
        normalized_created_by = str(created_by or "system").strip()
        normalized_scheduled_run_id = str(scheduled_run_id or "").strip()
        policy = get_publication_policy(policy_version)
        if not validate_completeness and policy.completeness_mode == "blocking":
            raise ValueError("A blocking publication policy cannot skip completeness validation.")

        def publish(connection):
            candidate_query = """
                WITH latest_observation AS (
                    SELECT canonical_job_id, external_job_id, source_ats, observed_at,
                           target_id, task_id,
                           ROW_NUMBER() OVER (
                               PARTITION BY canonical_job_id
                               ORDER BY observed_at DESC, observation_id DESC
                           ) AS observation_rank
                    FROM job_source_observations
                )
                SELECT DISTINCT j.canonical_job_id, j.company_id, c.canonical_name AS company,
                                j.title, j.location, j.canonical_url,
                                COALESCE(v.apply_url, '') AS apply_url,
                                j.lifecycle_state, j.first_seen_at, j.last_seen_at,
                                j.last_verified_at, j.current_version_id,
                                COALESCE(v.description, '') AS version_description,
                                COALESCE(v.location, '') AS version_location,
                                json_extract(v.payload_json, '$.application_destination') AS payload_application_destination,
                                json_extract(v.payload_json, '$.easy_apply_status') AS payload_easy_apply_status,
                                json_extract(v.payload_json, '$.easyApply') AS payload_easyApply,
                                json_extract(v.payload_json, '$.easy_apply') AS payload_easy_apply,
                                json_extract(v.payload_json, '$.workplace_arrangement') AS payload_workplace_arrangement,
                                json_extract(v.payload_json, '$.workplace_type') AS payload_workplace_type,
                                json_extract(v.payload_json, '$.workplaceType') AS payload_workplaceType,
                                json_extract(v.payload_json, '$.remote_type') AS payload_remote_type,
                                json_extract(v.payload_json, '$.seniority') AS payload_seniority,
                                json_extract(v.payload_json, '$.employment_type') AS payload_employment_type,
                                json_extract(v.payload_json, '$.company_logo') AS payload_company_logo,
                                json_extract(v.payload_json, '$.company_enrichment') AS payload_company_enrichment,
                                json_extract(v.payload_json, '$.ownership_status') AS payload_ownership_status,
                                json_extract(v.payload_json, '$.company_match_status') AS payload_company_match_status,
                                json_extract(v.payload_json, '$.dedupe_state') AS payload_dedupe_state,
                                json_extract(v.payload_json, '$.duplicate_state') AS payload_duplicate_state,
                                json_extract(v.payload_json, '$.dedupe_status') AS payload_dedupe_status,
                                json_extract(v.payload_json, '$.source_timestamps') AS payload_source_timestamps,
                                json_extract(v.payload_json, '$.normalized_source_metadata') AS payload_normalized_source_metadata,
                                json_extract(v.payload_json, '$.source_posted_at') AS payload_source_posted_at,
                                json_extract(v.payload_json, '$.posted_at') AS payload_posted_at,
                                json_extract(v.payload_json, '$.posted_at_estimated') AS payload_posted_at_estimated,
                                json_extract(v.payload_json, '$.date_posted') AS payload_date_posted,
                                json_extract(v.payload_json, '$.published_at') AS payload_published_at,
                                json_extract(v.payload_json, '$.source_closed_at') AS payload_source_closed_at,
                                json_extract(v.payload_json, '$.closed_at') AS payload_closed_at,
                                json_extract(v.payload_json, '$.closedAt') AS payload_closedAt,
                                o.external_job_id AS source_job_id,
                                o.source_ats,
                                o.observed_at AS observation_observed_at,
                                o.target_id AS source_target_id,
                                o.task_id AS source_task_id
                FROM canonical_jobs j
                JOIN canonical_companies c ON c.company_id = j.company_id
                LEFT JOIN job_posting_versions v ON v.version_id = j.current_version_id
                LEFT JOIN latest_observation o
                    ON o.canonical_job_id = j.canonical_job_id
                   AND o.observation_rank = 1
                WHERE j.lifecycle_state != 'closed'
                ORDER BY j.title, j.canonical_job_id
                LIMIT ? OFFSET ?
            """
            if not validate_completeness:
                candidate_query = """
                    SELECT j.canonical_job_id, j.company_id, c.canonical_name AS company,
                           j.title, j.location, j.canonical_url,
                           COALESCE(v.apply_url, '') AS apply_url,
                           j.lifecycle_state, j.current_version_id,
                           '' AS version_description, '' AS version_location
                    FROM canonical_jobs j
                    JOIN canonical_companies c ON c.company_id = j.company_id
                    LEFT JOIN job_posting_versions v ON v.version_id = j.current_version_id
                    WHERE j.lifecycle_state != 'closed'
                    ORDER BY j.title, j.canonical_job_id
                    LIMIT ? OFFSET ?
                """
            snapshot: list[dict[str, Any]] = []
            candidate_count = 0
            rejected_count = 0
            page_size = max(1, min(1000, int(batch_size)))
            offset = 0
            while True:
                candidate_rows = connection.execute(
                    candidate_query,
                    (page_size, offset),
                ).fetchall()
                if not candidate_rows:
                    break
                candidate_rows = _compact_publication_candidate_rows(candidate_rows)
                page_snapshot, rejected_rows = self._publication_rows_with_completeness(
                    candidate_rows,
                    policy=policy,
                    validate_completeness=validate_completeness,
                    focus_intelligence=self._focus_publication_intelligence(candidate_rows),
                )
                snapshot.extend(page_snapshot)
                if not dry_run:
                    self._persist_publication_rejections(
                        connection,
                        cycle_id=cycle_id,
                        rejected_rows=rejected_rows,
                    )
                candidate_count += len(candidate_rows)
                rejected_count += len(rejected_rows)
                offset += len(candidate_rows)
                if len(candidate_rows) < page_size:
                    break
            if dry_run:
                return {
                    "status": "dry_run",
                    "dry_run": True,
                    "candidate_count": candidate_count,
                    "eligible": len(snapshot),
                    "ineligible": rejected_count,
                    "batch_size": page_size,
                    "policy_version": policy.version,
                }
            previous = connection.execute(
                "SELECT publication_id FROM acquisition_publication_head WHERE head_id=1"
            ).fetchone()
            previous_publication_id = str(previous["publication_id"] or "") if previous is not None else ""
            _assert_publication_size_is_safe(
                connection,
                previous_publication_id=previous_publication_id,
                next_count=len(snapshot),
            )
            preflight = self._build_publication_preflight(
                connection,
                previous_publication_id=previous_publication_id,
                next_snapshot=snapshot,
                cycle_id=cycle_id,
                policy_version=policy.version,
            )
            connection.execute(
                """
                INSERT INTO acquisition_publications (
                    publication_id, cycle_id, status, snapshot_json, published_at, valid_until,
                    previous_publication_id, origin, created_by, scheduled_run_id,
                    preflight_json, policy_version
                ) VALUES (?, ?, 'valid', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    publication_id,
                    cycle_id,
                    _json(snapshot),
                    now,
                    str(valid_until or ""),
                    previous_publication_id,
                    normalized_origin,
                    normalized_created_by,
                    normalized_scheduled_run_id,
                    _json(preflight),
                    policy.version,
                ),
            )
            _insert_publication_jobs_batched(
                connection,
                publication_id=publication_id,
                canonical_job_ids=(str(row["canonical_job_id"]) for row in snapshot),
            )
            if previous_publication_id:
                changed = connection.execute(
                    """
                    UPDATE acquisition_publication_head
                    SET publication_id=?, updated_at=?
                    WHERE head_id=1 AND publication_id=?
                    """,
                    (publication_id, now, previous_publication_id),
                ).rowcount
                if changed != 1:
                    raise StalePublicationHeadError("Publication head changed during catalog republish.")
            else:
                inserted = connection.execute(
                    """
                    INSERT INTO acquisition_publication_head (head_id, publication_id, updated_at)
                    VALUES (1, ?, ?)
                    ON CONFLICT(head_id) DO NOTHING
                    """,
                    (publication_id, now),
                ).rowcount
                if inserted != 1:
                    raise StalePublicationHeadError("Publication head changed during catalog republish.")
            self._record_publication_audit(
                connection,
                publication_id=publication_id,
                event_type="publication_created",
                actor_user_id=normalized_created_by,
                previous_publication_id=previous_publication_id,
                payload={
                    "origin": normalized_origin,
                    "policy_version": policy.version,
                    "mode": "existing_catalog_republish",
                    "candidate_count": candidate_count,
                    "rejected_count": rejected_count,
                },
                created_at=now,
            )
            return publication_id

        return self._run_transaction(publish)

    def publish_staging_snapshot(
        self,
        *,
        cycle_id: str,
        valid_target_ids: Iterable[str],
        valid_until: str = "",
        origin: str = "system",
        created_by: str = "system",
        scheduled_run_id: str = "",
        policy_version: str = DEFAULT_PUBLICATION_POLICY_VERSION,
    ) -> str:
        """Create a non-public publication candidate; do not move the public head."""

        target_ids = tuple(str(item) for item in valid_target_ids if str(item).strip())
        if not target_ids:
            return ""
        now = utc_now_iso()
        publication_id = f"acq_staging_{uuid4().hex}"
        normalized_origin = _publication_origin(origin, default="system")
        normalized_created_by = str(created_by or "system").strip()
        normalized_scheduled_run_id = str(scheduled_run_id or "").strip()
        policy = get_publication_policy(policy_version)

        def publish(connection):
            if len(target_ids) > 500:
                connection.execute("DROP TABLE IF EXISTS temp.publication_target_ids")
                connection.execute("CREATE TEMP TABLE publication_target_ids (target_id TEXT PRIMARY KEY)")
                connection.executemany(
                    "INSERT INTO publication_target_ids(target_id) VALUES (?)",
                    [(target_id,) for target_id in target_ids],
                )
                target_scope = "EXISTS (SELECT 1 FROM temp.publication_target_ids pt WHERE pt.target_id = o.target_id)"
                target_scope_params: tuple[Any, ...] = ()
            else:
                placeholders = ",".join("?" for _ in target_ids)
                target_scope = f"o.target_id IN ({placeholders})"
                target_scope_params = target_ids
            candidate_rows = connection.execute(
                f"""
                SELECT DISTINCT j.canonical_job_id, j.company_id, c.canonical_name AS company,
                                j.title, j.location, j.canonical_url,
                                COALESCE(v.apply_url, '') AS apply_url,
                                j.lifecycle_state, j.first_seen_at, j.last_seen_at,
                                j.last_verified_at, j.current_version_id,
                                COALESCE(v.description, '') AS version_description,
                                COALESCE(v.location, '') AS version_location,
                                COALESCE(v.payload_json, '{{}}') AS version_payload_json,
                                (SELECT o.external_job_id FROM job_source_cycle_observations o
                                 WHERE o.canonical_job_id = j.canonical_job_id
                                 ORDER BY o.observed_at DESC, o.observation_id DESC LIMIT 1) AS source_job_id,
                                (SELECT o.source_ats FROM job_source_cycle_observations o
                                 WHERE o.canonical_job_id = j.canonical_job_id
                                 ORDER BY o.observed_at DESC, o.observation_id DESC LIMIT 1) AS source_ats,
                                (SELECT o.observed_at FROM job_source_cycle_observations o
                                 WHERE o.canonical_job_id = j.canonical_job_id
                                 ORDER BY o.observed_at DESC, o.observation_id DESC LIMIT 1) AS observation_observed_at,
                                (SELECT o.target_id FROM job_source_cycle_observations o
                                 WHERE o.canonical_job_id = j.canonical_job_id
                                 ORDER BY o.observed_at DESC, o.observation_id DESC LIMIT 1) AS source_target_id,
                                (SELECT o.task_id FROM job_source_cycle_observations o
                                 WHERE o.canonical_job_id = j.canonical_job_id
                                 ORDER BY o.observed_at DESC, o.observation_id DESC LIMIT 1) AS source_task_id
                FROM canonical_jobs j
                JOIN canonical_companies c ON c.company_id = j.company_id
                LEFT JOIN job_posting_versions v ON v.version_id = j.current_version_id
                JOIN job_source_cycle_observations o ON o.canonical_job_id = j.canonical_job_id
                WHERE {target_scope} AND o.cycle_id = ?
                  AND j.lifecycle_state IN ('active', 'stale', 'reposted')
                ORDER BY j.title, j.canonical_job_id
                """,
                (*target_scope_params, cycle_id),
            ).fetchall()
            snapshot, rejected_rows = self._publication_rows_with_completeness(
                candidate_rows,
                policy=policy,
                validate_completeness=False,
                focus_intelligence=self._focus_publication_intelligence(candidate_rows),
            )
            self._persist_publication_rejections(connection, cycle_id=cycle_id, rejected_rows=rejected_rows)
            previous = connection.execute(
                "SELECT publication_id FROM acquisition_publication_head WHERE head_id=1"
            ).fetchone()
            previous_publication_id = str(previous["publication_id"] or "") if previous is not None else ""
            preflight = self._build_publication_preflight(
                connection,
                previous_publication_id=previous_publication_id,
                next_snapshot=snapshot,
                cycle_id=cycle_id,
                policy_version=policy.version,
            )
            connection.execute(
                """
                INSERT INTO acquisition_publications (
                    publication_id, cycle_id, status, snapshot_json, published_at, valid_until,
                    previous_publication_id, origin, created_by, scheduled_run_id,
                    preflight_json, policy_version
                ) VALUES (?, ?, 'staging', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    publication_id, cycle_id, _json(snapshot), now, str(valid_until or ""),
                    previous_publication_id, normalized_origin, normalized_created_by,
                    normalized_scheduled_run_id, _json(preflight), policy.version,
                ),
            )
            connection.executemany(
                "INSERT INTO acquisition_publication_jobs (publication_id, canonical_job_id) VALUES (?, ?)",
                [(publication_id, str(row["canonical_job_id"])) for row in snapshot],
            )
            connection.execute(
                "UPDATE acquisition_cycles SET jobs_published=?, updated_at=? WHERE cycle_id=?",
                (len(snapshot), now, cycle_id),
            )
            for target_id in target_ids:
                target_published = connection.execute(
                    """
                    SELECT COUNT(DISTINCT pj.canonical_job_id) AS count
                    FROM acquisition_publication_jobs pj
                    JOIN job_source_cycle_observations o ON o.canonical_job_id = pj.canonical_job_id
                    WHERE pj.publication_id=? AND o.target_id=? AND o.cycle_id=?
                    """,
                    (publication_id, target_id, cycle_id),
                ).fetchone()["count"]
                connection.execute(
                    "UPDATE acquisition_tasks SET jobs_published=?, updated_at=? WHERE cycle_id=? AND target_id=?",
                    (int(target_published or 0), now, cycle_id, target_id),
                )
            return publication_id

        return self._run_transaction(publish)

    def get_staging_catalog(self, *, publication_id: str = "", limit: int = 50, offset: int = 0) -> dict[str, Any]:
        with self._connect() as connection:
            if publication_id:
                publication = connection.execute(
                    "SELECT publication_id, cycle_id, status, published_at, valid_until, snapshot_json, "
                    "previous_publication_id, origin, created_by, scheduled_run_id, preflight_json, policy_version "
                    "FROM acquisition_publications WHERE publication_id=? AND status='staging'",
                    (publication_id,),
                ).fetchone()
            else:
                publication = connection.execute(
                    "SELECT publication_id, cycle_id, status, published_at, valid_until, snapshot_json, "
                    "previous_publication_id, origin, created_by, scheduled_run_id, preflight_json, policy_version "
                    "FROM acquisition_publications WHERE status='staging' ORDER BY published_at DESC LIMIT 1"
                ).fetchone()
        if publication is None:
            return {"jobs": [], "total": 0, "publication": None, "freshness": "unpublished"}
        snapshot = _decode(publication["snapshot_json"], [])
        jobs = snapshot if isinstance(snapshot, list) else []
        start = max(0, int(offset))
        page = jobs[start : start + max(1, int(limit))]
        read_model = self._publication_read_model(
            _dict_row(publication),
            previous_exists=bool(
                publication["previous_publication_id"]
                and self._publication_exists(str(publication["previous_publication_id"]))
            ),
        )
        return {
            "jobs": page,
            "total": len(jobs),
            "publication": read_model,
            "freshness": "staging",
        }

    def promote_staging_publication(
        self,
        publication_id: str,
        *,
        expected_previous_publication_id: str | None = None,
        origin: str = "administrator",
        created_by: str = "",
        scheduled_run_id: str = "",
        policy_version: str = DEFAULT_PUBLICATION_POLICY_VERSION,
    ) -> str:
        """Move one reviewed staging snapshot to the public valid head."""

        now = utc_now_iso()

        def promote(connection):
            row = connection.execute(
                "SELECT * FROM acquisition_publications WHERE publication_id=?",
                (publication_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Staging publication '{publication_id}' not found.")
            if str(row["status"] or "") != "staging":
                raise ValueError("Only a staging publication can be promoted.")
            previous = connection.execute(
                "SELECT publication_id FROM acquisition_publication_head WHERE head_id=1"
            ).fetchone()
            previous_id = str(previous["publication_id"] or "") if previous is not None else ""
            if expected_previous_publication_id is not None and str(expected_previous_publication_id or "") != previous_id:
                raise StalePublicationHeadError(
                    f"Publication head changed; expected '{expected_previous_publication_id or ''}', found '{previous_id}'."
                )
            normalized_origin = _publication_origin(origin, default="administrator")
            normalized_created_by = str(created_by or "system").strip()
            normalized_scheduled_run_id = str(scheduled_run_id or "").strip()
            policy = get_publication_policy(policy_version)
            snapshot = _decode(row["snapshot_json"], [])
            snapshot_rows = snapshot if isinstance(snapshot, list) else []
            for snapshot_row in snapshot_rows:
                if not isinstance(snapshot_row, Mapping):
                    continue
                expected_version = str(snapshot_row.get("current_version_id") or "")
                canonical_id = str(snapshot_row.get("canonical_job_id") or "")
                if not expected_version or not canonical_id:
                    continue
                current_version = connection.execute(
                    "SELECT current_version_id FROM canonical_jobs WHERE canonical_job_id=?",
                    (canonical_id,),
                ).fetchone()
                if current_version is None or str(current_version["current_version_id"] or "") != expected_version:
                    raise StalePublicationHeadError(
                        f"Publication candidate '{publication_id}' is stale for canonical job '{canonical_id}'."
                    )
            preflight = self._build_publication_preflight(
                connection,
                previous_publication_id=previous_id,
                next_snapshot=snapshot_rows,
                cycle_id=str(row["cycle_id"] or ""),
                policy_version=policy.version,
            )
            connection.execute(
                """
                UPDATE acquisition_publications
                SET status='valid', previous_publication_id=?, origin=?, created_by=?,
                    scheduled_run_id=?, preflight_json=?, policy_version=?
                WHERE publication_id=?
                """,
                (
                    previous_id, normalized_origin, normalized_created_by,
                    normalized_scheduled_run_id, _json(preflight), policy.version, publication_id,
                ),
            )
            if previous_id:
                changed = connection.execute(
                    """
                    UPDATE acquisition_publication_head
                    SET publication_id=?, updated_at=?
                    WHERE head_id=1 AND publication_id=?
                    """,
                    (publication_id, now, previous_id),
                ).rowcount
                if changed != 1:
                    raise StalePublicationHeadError("Publication head changed during promotion.")
            else:
                inserted = connection.execute(
                    """
                    INSERT INTO acquisition_publication_head (head_id, publication_id, updated_at)
                    VALUES (1, ?, ?)
                    ON CONFLICT(head_id) DO NOTHING
                    """,
                    (publication_id, now),
                ).rowcount
                if inserted != 1:
                    raise StalePublicationHeadError("Publication head changed during promotion.")
            self._record_publication_audit(
                connection,
                publication_id=publication_id,
                event_type="publication_created",
                actor_user_id=normalized_created_by,
                previous_publication_id=previous_id,
                payload={"origin": normalized_origin, "policy_version": policy.version},
                created_at=now,
            )
            return publication_id

        return self._run_transaction(promote)

    def list_cycles(self, *, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM acquisition_cycles ORDER BY scheduled_at DESC LIMIT ? OFFSET ?",
                (max(1, int(limit)), max(0, int(offset))),
            ).fetchall()
        return [_dict_row(row) for row in rows]

    def get_cycle(self, cycle_id: str) -> dict[str, Any]:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM acquisition_cycles WHERE cycle_id = ?", (cycle_id,)).fetchone()
        if row is None:
            raise KeyError(f"Acquisition cycle '{cycle_id}' not found.")
        return _dict_row(row)

    def list_cycle_targets(self, cycle_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT t.*, a.task_id, a.status AS task_status, a.attempt_count,
                       a.complete_snapshot, a.valid_snapshot, a.credible_evidence,
                       a.requests_avoided, a.credits_avoided, a.jobs_observed,
                       a.jobs_new, a.jobs_updated, a.jobs_unchanged, a.jobs_closed,
                       a.jobs_rejected, a.jobs_duplicates, a.jobs_published,
                       a.collection_metadata_json AS task_collection_metadata_json,
                       a.error_code AS task_error_code,
                       a.error_message AS task_error_message
                FROM acquisition_tasks a
                JOIN acquisition_targets t ON t.target_id = a.target_id
                WHERE a.cycle_id = ?
                ORDER BY t.target_kind, t.display_name
                """,
                (cycle_id,),
            ).fetchall()
            request_rows = connection.execute(
                "SELECT * FROM acquisition_requests WHERE cycle_id = ? ORDER BY started_at, request_id",
                (cycle_id,),
            ).fetchall()
        requests_by_target: dict[str, list[dict[str, Any]]] = {}
        for row in request_rows:
            payload = _dict_row(row)
            requests_by_target.setdefault(str(payload["target_id"]), []).append(payload)
        result = []
        for row in rows:
            payload = self._target_payload(_dict_row(row))
            target_requests = requests_by_target.get(str(payload["target_id"]), [])
            payload["task"] = {
                key: payload.pop(key)
                for key in list(payload)
                if key.startswith("task_")
                or key
                in {
                    "attempt_count",
                    "complete_snapshot",
                    "valid_snapshot",
                    "credible_evidence",
                    "requests_avoided",
                    "credits_avoided",
                    "jobs_observed",
                    "jobs_new",
                    "jobs_updated",
                    "jobs_unchanged",
                    "jobs_closed",
                    "jobs_rejected",
                    "jobs_duplicates",
                    "jobs_published",
                }
            }
            payload["task"]["reconciliation"] = _decode(payload["task"].pop("task_reconciliation_json", "{}"), {})
            payload["task"]["quality_warnings"] = _decode(payload["task"].pop("task_quality_warnings_json", "[]"), [])
            payload["task"]["collection"] = _decode(payload["task"].pop("task_collection_metadata_json", "{}"), {})
            payload["requests"] = [self._request_payload(item) for item in target_requests]
            payload["detail_requests"] = payload["requests"]
            payload["requested_urls"] = [item["request_url"] for item in payload["requests"]]
            payload["request_count"] = len(payload["requests"])
            payload["redirect_count"] = sum(
                1 for item in payload["requests"] if bool((item.get("detail") or {}).get("redirected"))
            )
            payload["redirects"] = payload["redirect_count"]
            payload["request_modes"] = sorted({str(item.get("mode") or "direct") for item in payload["requests"]})
            payload["direct_proxy_mode"] = (
                payload["request_modes"][0] if len(payload["request_modes"]) == 1 else payload["request_modes"]
            )
            payload["reserved_credits"] = sum(int(item.get("credits_estimated") or 0) for item in payload["requests"])
            payload["actual_credits"] = sum(int(item.get("credits_actual") or 0) for item in payload["requests"])
            payload["jobs_per_request"] = (
                round(int(payload["task"].get("jobs_observed") or 0) / len(payload["requests"]), 2)
                if payload["requests"]
                else 0
            )
            payload["new_jobs_per_request"] = (
                round(int(payload["task"].get("jobs_new") or 0) / len(payload["requests"]), 2)
                if payload["requests"]
                else 0
            )
            for count_key in (
                "jobs_observed",
                "jobs_new",
                "jobs_updated",
                "jobs_unchanged",
                "jobs_closed",
                "jobs_rejected",
                "jobs_duplicates",
            ):
                payload[count_key] = int(payload["task"].get(count_key) or 0)
            payload["avoided_requests"] = int(payload["task"].get("requests_avoided") or 0)
            payload["avoided_credits"] = int(payload["task"].get("credits_avoided") or 0)
            payload["jobs_published"] = int(payload["task"].get("jobs_published") or 0)
            payload["valid_empty"] = bool(payload["task"].get("valid_snapshot")) and payload["jobs_observed"] == 0
            payload["failed_empty"] = not bool(payload["task"].get("valid_snapshot")) and payload["jobs_observed"] == 0
            payload["cost_per_new_publication"] = (
                round(payload["actual_credits"] / payload["jobs_new"], 2) if payload["jobs_new"] else 0
            )
            payload["yield_per_request"] = round(
                payload["jobs_observed"] / payload["request_count"], 2
            ) if payload["request_count"] else 0
            payload["cost_per_produced_job"] = round(
                payload["actual_credits"] / payload["jobs_observed"], 2
            ) if payload["jobs_observed"] else 0
            payload["last_productive_at"] = str(payload.get("last_success_at") or "")
            payload["consecutive_zero_yield_attempts"] = int(payload.get("zero_yield_streak") or 0)
            payload["productivity_timestamp"] = (
                payload.get("last_success_at") if payload.get("maturity_state") == "productive" else ""
            )
            payload["failure_reason"] = str(
                payload.get("task", {}).get("task_error_message") or payload.get("state_transition_reason") or ""
            )
            payload["freshness_status"] = self._freshness_status(payload.get("last_success_at"))
            result.append(payload)
        return result

    def list_cycle_task_ids(self, cycle_id: str) -> dict[str, str]:
        """Return the cycle task mapping without fetching target payloads."""

        with self._connect() as connection:
            rows = connection.execute(
                "SELECT target_id, task_id FROM acquisition_tasks WHERE cycle_id = ?",
                (cycle_id,),
            ).fetchall()
        return {
            str(row["target_id"] or "").strip(): str(row["task_id"] or "").strip()
            for row in rows
            if str(row["target_id"] or "").strip() and str(row["task_id"] or "").strip()
        }

    def get_cycle_source_metrics(self, cycle_id: str) -> list[dict[str, Any]]:
        """Report yield and reconciled cost for every requested source URL."""

        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT r.target_id, r.request_url,
                       COUNT(*) AS request_count,
                       SUM(r.credits_actual) AS actual_credits,
                       SUM(r.jobs_returned) AS raw_jobs_returned,
                       SUM(r.credits_estimated) AS reserved_credits,
                       MAX(t.jobs_observed) AS jobs_observed,
                       MAX(t.jobs_new) AS jobs_new,
                       MAX(t.jobs_updated) AS jobs_updated,
                       MAX(t.jobs_rejected) AS jobs_rejected,
                       MAX(t.jobs_closed) AS jobs_closed,
                       MAX(t.jobs_duplicates) AS jobs_duplicates,
                       MAX(t.jobs_published) AS jobs_published
                FROM acquisition_requests r
                JOIN acquisition_tasks t ON t.task_id = r.task_id
                WHERE r.cycle_id = ?
                GROUP BY r.target_id, r.request_url
                ORDER BY r.target_id, r.request_url
                """,
                (cycle_id,),
            ).fetchall()
            redirect_rows = connection.execute(
                """
                SELECT target_id, request_url, COUNT(*) AS count
                FROM acquisition_requests
                WHERE cycle_id=? AND detail_json LIKE '%\"redirected\":true%'
                GROUP BY target_id, request_url
                """,
                (cycle_id,),
            ).fetchall()
        redirect_counts = {
            (str(row["target_id"]), str(row["request_url"])): int(row["count"] or 0)
            for row in redirect_rows
        }
        metrics = []
        for row in rows:
            payload = _dict_row(row)
            actual_credits = int(payload.get("actual_credits") or 0)
            jobs_new = int(payload.get("jobs_new") or 0)
            payload.update(
                {
                    "request_count": int(payload.get("request_count") or 0),
                    "actual_credits": actual_credits,
                    "reserved_credits": int(payload.get("reserved_credits") or 0),
                    "raw_jobs_returned": int(payload.get("raw_jobs_returned") or 0),
                    "jobs_observed": int(payload.get("jobs_observed") or 0),
                    "jobs_new": jobs_new,
                    "jobs_updated": int(payload.get("jobs_updated") or 0),
                    "jobs_rejected": int(payload.get("jobs_rejected") or 0),
                    "jobs_closed": int(payload.get("jobs_closed") or 0),
                    "jobs_duplicates": int(payload.get("jobs_duplicates") or 0),
                    "jobs_published": int(payload.get("jobs_published") or 0),
                    "cost_per_new_job": round(actual_credits / jobs_new, 2) if jobs_new else 0,
                    "cost_per_new_published_job": round(
                        actual_credits / int(payload.get("jobs_published") or 0), 2
                    )
                    if int(payload.get("jobs_published") or 0)
                    else 0,
                    "yield_per_request": round(
                        int(payload.get("jobs_observed") or 0) / int(payload.get("request_count") or 1), 2
                    ),
                    "cost_per_produced_job": round(
                        actual_credits / int(payload.get("jobs_observed") or 0), 2
                    ) if int(payload.get("jobs_observed") or 0) else 0,
                }
            )
            payload["redirect_count"] = redirect_counts.get(
                (str(payload.get("target_id") or ""), str(payload.get("request_url") or "")), 0
            )
            metrics.append(payload)
        return metrics

    def get_cycle_report(self, cycle_id: str) -> dict[str, Any]:
        cycle = self.get_cycle(cycle_id)
        targets = self.list_cycle_targets(cycle_id)
        source_metrics = self.get_cycle_source_metrics(cycle_id)
        with self._connect() as connection:
            request_counts = connection.execute(
                """
                SELECT
                    SUM(CASE WHEN status='uncertain' THEN 1 ELSE 0 END) AS uncertain,
                    SUM(CASE WHEN status IN ('dispatching', 'sent') AND completed_at='' THEN 1 ELSE 0 END) AS dispatching
                FROM acquisition_requests WHERE cycle_id=?
                """,
                (cycle_id,),
            ).fetchone()
            last_publication = connection.execute(
                """
                SELECT publication_id, cycle_id, status, published_at, valid_until
                FROM acquisition_publications
                WHERE status = 'valid'
                ORDER BY published_at DESC
                LIMIT 1
                """
            ).fetchone()
            rejection_rows = connection.execute(
                """
                SELECT reason_code, COUNT(*) AS count
                FROM acquisition_job_rejections
                WHERE cycle_id=?
                GROUP BY reason_code ORDER BY reason_code
                """,
                (cycle_id,),
            ).fetchall()
            redirect_count = connection.execute(
                """
                SELECT COUNT(*) AS count FROM acquisition_requests
                WHERE cycle_id=? AND detail_json LIKE '%\"redirected\":true%'
                """,
                (cycle_id,),
            ).fetchone()
            mode_rows = connection.execute(
                "SELECT mode, COUNT(*) AS count FROM acquisition_requests WHERE cycle_id=? GROUP BY mode",
                (cycle_id,),
            ).fetchall()
        rejection_reasons = {str(row["reason_code"]): int(row["count"] or 0) for row in rejection_rows}
        mode_counts = {str(row["mode"] or "direct"): int(row["count"] or 0) for row in mode_rows}
        observed_jobs = int(cycle.get("jobs_observed") or 0)
        actual_credits = int(cycle.get("actual_credits") or 0)
        report = {
            "contract_version": "phase_b_catalog_report_v1",
            "cycle": cycle,
            "targets": targets,
            "source_metrics": source_metrics,
            "metrics": {
                "request_count": int(cycle.get("actual_requests") or 0),
                "redirect_count": int(redirect_count["count"] or 0),
                "direct_proxy_mode": mode_counts,
                "reserved_credits": int(cycle.get("reserved_credits") or 0),
                "actual_credits": actual_credits,
                "reserved_cost": int(cycle.get("reserved_credits") or 0),
                "actual_cost": actual_credits,
                "observed": observed_jobs,
                "new": int(cycle.get("jobs_new") or 0),
                "updated": int(cycle.get("jobs_updated") or 0),
                "duplicate": int(cycle.get("jobs_duplicates") or 0),
                "rejected": int(cycle.get("jobs_rejected") or 0),
                "closed": int(cycle.get("jobs_closed") or 0),
                "published": int(cycle.get("jobs_published") or 0),
                "yield_per_request": round(
                    observed_jobs / int(cycle.get("actual_requests") or 1), 2
                ) if int(cycle.get("actual_requests") or 0) else 0,
                "cost_per_produced_job": round(actual_credits / observed_jobs, 2) if observed_jobs else 0,
                "last_productive_time": max(
                    (str(target.get("last_productive_at") or "") for target in targets),
                    default="",
                ),
                "consecutive_zero_yield_attempts": max(
                    (int(target.get("consecutive_zero_yield_attempts") or 0) for target in targets),
                    default=0,
                ),
            },
            "rejection_reasons": rejection_reasons,
            "controls": {
                "forecasted_requests": int(cycle.get("forecast_requests") or 0),
                "forecasted_credits": int(cycle.get("forecast_credits") or 0),
                "reserved_requests": int(cycle.get("reserved_requests") or 0),
                "reserved_credits": int(cycle.get("reserved_credits") or 0),
                "actual_requests": int(cycle.get("actual_requests") or 0),
                "actual_credits": int(cycle.get("actual_credits") or 0),
                "uncertain_requests": int(request_counts["uncertain"] or 0),
                "dispatching_requests": int(request_counts["dispatching"] or 0),
            },
            "publication": {
                "publication_id": str(cycle.get("publication_id") or ""),
                "published": bool(str(cycle.get("publication_id") or "")),
            },
            "last_valid_publication": _dict_row(last_publication) if last_publication is not None else None,
        }
        report["quality"] = self.get_quality_metrics(cycle_id)
        return report

    def get_quality_metrics(self, cycle_id: str = "") -> dict[str, Any]:
        """Return report-only quality counts by source dimensions."""
        where = "WHERE COALESCE(t.quarantined, 0)=0"
        if str(cycle_id or "").strip():
            where += " AND e.cycle_id=?"
        params: tuple[Any, ...] = (str(cycle_id),) if str(cycle_id or "").strip() else ()
        with self._connect() as connection:
            rows = connection.execute(
                f"""
                SELECT e.warning_code, e.severity, e.connector, e.target_id, e.employer_name, e.source_token,
                       COUNT(*) AS count
                FROM acquisition_quality_events e
                LEFT JOIN acquisition_targets t ON t.target_id=e.target_id
                {where}
                GROUP BY e.warning_code, e.severity, e.connector, e.target_id, e.employer_name, e.source_token
                ORDER BY count DESC, e.warning_code
                """,
                params,
            ).fetchall()
        by_warning: dict[str, int] = {}
        dimensions: list[dict[str, Any]] = []
        for row in rows:
            warning = str(row["warning_code"] or "unknown")
            by_warning[warning] = by_warning.get(warning, 0) + int(row["count"] or 0)
            dimensions.append({
                "warning_code": warning,
                "severity": str(row["severity"] or "warning"),
                "connector": str(row["connector"] or ""),
                "target_id": str(row["target_id"] or ""),
                "employer_name": str(row["employer_name"] or ""),
                "source_token": str(row["source_token"] or ""),
                "count": int(row["count"] or 0),
            })
        return {"mode": "report_only", "event_count": sum(by_warning.values()), "by_warning": by_warning, "by_source": dimensions}

    def get_latest_report(self) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT cycle_id FROM acquisition_cycles ORDER BY scheduled_at DESC LIMIT 1"
            ).fetchone()
        return self.get_cycle_report(str(row["cycle_id"])) if row is not None else None

    def get_public_catalog(self, *, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        with self._connect() as connection:
            publication = connection.execute(
                """
                SELECT publication_id, cycle_id, status, published_at, valid_until, snapshot_json,
                       previous_publication_id, origin, created_by, scheduled_run_id,
                       preflight_json, policy_version
                FROM acquisition_publications
                WHERE publication_id = COALESCE(
                    (SELECT publication_id FROM acquisition_publication_head WHERE head_id = 1),
                    (SELECT publication_id FROM acquisition_publications WHERE status = 'valid' ORDER BY published_at DESC LIMIT 1)
                ) AND status = 'valid'
                LIMIT 1
                """
            ).fetchone()
        if publication is None:
            return {
                "jobs": [],
                "total": 0,
                "publication": None,
                "freshness": "unpublished",
            }
        snapshot = _decode(publication["snapshot_json"], [])
        jobs = snapshot if isinstance(snapshot, list) else []
        start = max(0, int(offset))
        end = start + max(1, int(limit))
        read_model = self._publication_read_model(
            _dict_row(publication),
            previous_exists=bool(
                publication["previous_publication_id"]
                and self._publication_exists(str(publication["previous_publication_id"]))
            ),
        )
        return {
            "jobs": jobs[start:end],
            "total": len(jobs),
            "publication": read_model,
            "freshness": "valid",
        }

    def _publication_exists(self, publication_id: str) -> bool:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM acquisition_publications WHERE publication_id=?",
                (str(publication_id or ""),),
            ).fetchone()
        return row is not None

    def get_target_history(self, target_id: str) -> dict[str, Any]:
        with self._connect() as connection:
            target = connection.execute(
                "SELECT * FROM acquisition_targets WHERE target_id = ?", (target_id,)
            ).fetchone()
            attempts = connection.execute(
                "SELECT * FROM acquisition_target_attempts WHERE target_id = ? ORDER BY started_at DESC",
                (target_id,),
            ).fetchall()
            requests = connection.execute(
                "SELECT * FROM acquisition_requests WHERE target_id = ? ORDER BY started_at DESC",
                (target_id,),
            ).fetchall()
        if target is None:
            raise KeyError(f"Acquisition target '{target_id}' not found.")
        return {
            "target": self._target_payload(_dict_row(target)),
            "attempts": [_dict_row(row) for row in attempts],
            "requests": [self._request_payload(_dict_row(row)) for row in requests],
        }

    def get_source_state_summary(self, target_id: str) -> dict[str, int]:
        """Return active/stale/unknown/closed source-state counts for reconciliation."""

        with self._connect() as connection:
            rows = connection.execute(
                "SELECT lifecycle_state, COUNT(*) AS count FROM job_source_states WHERE target_id=? GROUP BY lifecycle_state",
                (str(target_id or ""),),
            ).fetchall()
        return {str(row["lifecycle_state"] or "unknown"): int(row["count"] or 0) for row in rows}

    # Admin Job Import dashboard -----------------------------------------

    @staticmethod
    def _admin_import_payload(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
        if row is None:
            return None
        payload = _dict_row(row) if hasattr(row, "keys") else dict(row)
        for field, default in (("source_ids_json", []), ("scope_json", {}), ("plan_json", {})):
            raw = payload.pop(field, "")
            decoded = _decode(raw, default)
            payload[field.removesuffix("_json")] = decoded
        return payload

    def create_job_import(
        self,
        *,
        idempotency_key: str,
        requested_by: str,
        source_ids: Iterable[str],
        scope: Mapping[str, Any],
        plan: Mapping[str, Any],
    ) -> dict[str, Any]:
        normalized_key = str(idempotency_key or "").strip()
        if not normalized_key:
            raise ValueError("idempotency_key is required")
        now = utc_now_iso()
        import_id = f"job_import_{uuid4().hex}"
        source_values = [str(item).strip() for item in source_ids if str(item).strip()]

        def write(connection):
            existing = connection.execute(
                "SELECT * FROM admin_job_imports WHERE idempotency_key=?",
                (normalized_key,),
            ).fetchone()
            if existing is not None:
                return self._admin_import_payload(existing)
            connection.execute(
                """
                INSERT INTO admin_job_imports (
                    import_id, idempotency_key, status, requested_by, source_ids_json,
                    scope_json, plan_json, created_at, updated_at
                ) VALUES (?, ?, 'queued', ?, ?, ?, ?, ?, ?)
                """,
                (
                    import_id,
                    normalized_key,
                    str(requested_by or ""),
                    _json(source_values),
                    _json(dict(scope)),
                    _json(dict(plan)),
                    now,
                    now,
                ),
            )
            connection.execute(
                """
                INSERT INTO admin_job_audit_events (
                    event_id, import_id, actor_user_id, event_type, payload_json, created_at
                ) VALUES (?, ?, ?, 'import_queued', ?, ?)
                """,
                (f"admin_audit_{uuid4().hex}", import_id, str(requested_by or ""), _json({"plan": dict(plan)}), now),
            )
            return self._admin_import_payload(
                connection.execute("SELECT * FROM admin_job_imports WHERE import_id=?", (import_id,)).fetchone()
            )

        return self._run_transaction(write) or {}

    def get_job_import(self, import_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM admin_job_imports WHERE import_id=?", (str(import_id or ""),)).fetchone()
        return self._admin_import_payload(row)

    def list_job_imports(self, *, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        self.reconcile_terminal_job_imports()
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM admin_job_imports ORDER BY created_at DESC, import_id DESC LIMIT ? OFFSET ?",
                (max(1, min(200, int(limit))), max(0, int(offset))),
            ).fetchall()
        return [item for row in rows if (item := self._admin_import_payload(row)) is not None]

    def claim_next_job_import(
        self,
        *,
        lease_owner: str = "runr-worker",
        worker_role: str = "acquisition",
    ) -> dict[str, Any] | None:
        if str(worker_role or "").strip().casefold() != "acquisition":
            return None
        now = utc_now_iso()

        def claim(connection):
            row = connection.execute(
                "SELECT * FROM admin_job_imports WHERE status='queued' ORDER BY created_at, import_id LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            updated = connection.execute(
                """
                UPDATE admin_job_imports
                SET status='running', started_at=?, updated_at=?, error_code='', error_message=?
                WHERE import_id=? AND status='queued'
                """,
                (now, now, str(lease_owner or ""), str(row["import_id"])),
            )
            if updated.rowcount != 1:
                return None
            connection.execute(
                """
                INSERT INTO admin_job_audit_events (
                    event_id, import_id, actor_user_id, event_type, payload_json, created_at
                ) VALUES (?, ?, ?, 'import_claimed', ?, ?)
                """,
                (f"admin_audit_{uuid4().hex}", str(row["import_id"]), str(lease_owner or ""), _json({}), now),
            )
            return self._admin_import_payload(
                connection.execute("SELECT * FROM admin_job_imports WHERE import_id=?", (str(row["import_id"]),)).fetchone()
            )

        return self._run_transaction(claim)

    def attach_job_import_cycle(self, import_id: str, cycle_id: str) -> None:
        now = utc_now_iso()
        with self._connect() as connection:
            connection.execute(
                "UPDATE admin_job_imports SET cycle_id=?, updated_at=? WHERE import_id=?",
                (str(cycle_id or ""), now, str(import_id or "")),
            )

    def complete_job_import(
        self,
        import_id: str,
        *,
        status: str,
        cycle_id: str = "",
        error_code: str = "",
        error_message: str = "",
    ) -> dict[str, Any] | None:
        now = utc_now_iso()
        finished = now if status in {"completed", "failed", "blocked", "needs_attention"} else ""
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE admin_job_imports
                SET status=?, cycle_id=CASE WHEN ? != '' THEN ? ELSE cycle_id END,
                    error_code=?, error_message=?, completed_at=CASE WHEN ? != '' THEN ? ELSE completed_at END,
                    updated_at=?
                WHERE import_id=?
                """,
                (
                    str(status or "needs_attention"),
                    str(cycle_id or ""),
                    str(cycle_id or ""),
                    str(error_code or ""),
                    str(error_message or "")[:500],
                    finished,
                    finished,
                    now,
                    str(import_id or ""),
                ),
            )
            connection.execute(
                """
                INSERT INTO admin_job_audit_events (
                    event_id, import_id, actor_user_id, event_type, payload_json, created_at
                ) VALUES (?, ?, '', 'import_completed', ?, ?)
                """,
                (
                    f"admin_audit_{uuid4().hex}",
                    str(import_id or ""),
                    _json({"status": str(status or ""), "cycle_id": str(cycle_id or ""), "error_code": str(error_code or "")}),
                    now,
                ),
            )
        return self.get_job_import(import_id)

    def reconcile_terminal_job_imports(self) -> int:
        """Close imports whose durable acquisition cycle already reached a terminal state."""

        now = utc_now_iso()

        def reconcile(connection) -> int:
            rows = connection.execute(
                """
                SELECT i.import_id, i.cycle_id, c.status AS cycle_status,
                       c.error_code AS cycle_error_code, c.error_message AS cycle_error_message
                FROM admin_job_imports i
                JOIN acquisition_cycles c ON c.cycle_id=i.cycle_id
                WHERE i.status='running'
                  AND c.status IN ('completed', 'degraded', 'failed', 'blocked', 'recovery_required')
                ORDER BY i.created_at, i.import_id
                """
            ).fetchall()
            for row in rows:
                cycle_status = str(row["cycle_status"] or "")
                import_status = {
                    "completed": "completed",
                    "failed": "failed",
                    "degraded": "needs_attention",
                    "blocked": "needs_attention",
                    "recovery_required": "needs_attention",
                }.get(cycle_status, "needs_attention")
                error_code = str(row["cycle_error_code"] or "")
                error_message = str(row["cycle_error_message"] or "")
                if import_status == "needs_attention" and not error_code:
                    error_code = "cycle_degraded"
                if import_status == "needs_attention" and not error_message:
                    error_message = "Acquisition cycle completed with one or more source errors."
                connection.execute(
                    """
                    UPDATE admin_job_imports
                    SET status=?, error_code=?, error_message=?, completed_at=?, updated_at=?
                    WHERE import_id=? AND status='running'
                    """,
                    (import_status, error_code, error_message[:500], now, now, str(row["import_id"])),
                )
                connection.execute(
                    """
                    INSERT INTO admin_job_audit_events (
                        event_id, import_id, actor_user_id, event_type, payload_json, created_at
                    ) VALUES (?, ?, '', 'import_reconciled', ?, ?)
                    """,
                    (
                        f"admin_audit_{uuid4().hex}",
                        str(row["import_id"]),
                        _json({"cycle_id": str(row["cycle_id"]), "cycle_status": cycle_status, "status": import_status}),
                        now,
                    ),
                )
            return len(rows)

        return int(self._run_transaction(reconcile) or 0)

    def requeue_stale_job_imports(self, *, stale_after_seconds: int = 900) -> int:
        """Return long-expired running imports to the durable worker queue."""

        now = utc_now_iso()
        cutoff = utc_plus_seconds(-max(60, int(stale_after_seconds)))

        def requeue(connection) -> int:
            rows = connection.execute(
                """
                SELECT i.import_id, i.cycle_id
                FROM admin_job_imports i
                JOIN acquisition_cycles c ON c.cycle_id=i.cycle_id
                WHERE i.status='running'
                  AND c.status='running'
                  AND c.lease_expires_at <= ?
                  AND i.updated_at <= ?
                ORDER BY i.created_at, i.import_id
                """,
                (now, cutoff),
            ).fetchall()
            for row in rows:
                connection.execute(
                    """
                    UPDATE admin_job_imports
                    SET status='queued', started_at='', completed_at='',
                        error_code='stale_lease_reclaimed',
                        error_message='Worker lease expired; import returned to the durable queue.',
                        updated_at=?
                    WHERE import_id=? AND status='running'
                    """,
                    (now, str(row["import_id"])),
                )
                connection.execute(
                    """
                    INSERT INTO admin_job_audit_events (
                        event_id, import_id, actor_user_id, event_type, payload_json, created_at
                    ) VALUES (?, ?, '', 'import_requeued_stale_lease', ?, ?)
                    """,
                    (
                        f"admin_audit_{uuid4().hex}",
                        str(row["import_id"]),
                        _json({"cycle_id": str(row["cycle_id"]), "stale_after_seconds": max(60, int(stale_after_seconds))}),
                        now,
                    ),
                )
            return len(rows)

        return int(self._run_transaction(requeue) or 0)

    def _review_job_payload(self, row: Mapping[str, Any], *, rejected: bool = False) -> dict[str, Any]:
        payload = _dict_row(row) if hasattr(row, "keys") else dict(row)
        raw_payload = _decode(payload.pop("version_payload_json", payload.pop("detail_json", "{}")), {})
        if not isinstance(raw_payload, Mapping):
            raw_payload = {}
        payload["source_payload"] = dict(raw_payload)
        payload["rejected"] = bool(rejected)
        payload["review_state"] = "not_accepted" if rejected else "needs_review"
        decision = str(payload.get("decision") or "").strip()
        if decision in {"approved", "not_accepted"}:
            payload["review_state"] = decision
        if payload.get("is_live"):
            payload["review_state"] = "already_live"
        payload["is_publishable"] = bool(
            not rejected
            and decision == "approved"
            and str(payload.get("apply_url") or "").startswith("https://")
            and str(payload.get("lifecycle_state") or "") in {"active", "stale", "reposted"}
        )
        warnings: list[str] = []
        if not str(payload.get("description") or "").strip():
            warnings.append("description_missing")
        if not str(payload.get("location") or "").strip():
            warnings.append("location_missing")
        if not str(payload.get("company_profile_json") or "").strip():
            warnings.append("company_information_pending")
        payload["quality_warnings"] = warnings
        return payload

    def list_review_jobs(
        self,
        *,
        import_id: str = "",
        status: str = "needs_review",
        search: str = "",
        source_id: str = "",
        location: str = "",
        missing: str = "",
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        normalized_import_id = str(import_id or "").strip()
        predicates = ["i.import_id = ?"] if normalized_import_id else ["i.import_id = (SELECT import_id FROM admin_job_imports WHERE cycle_id=o.cycle_id ORDER BY created_at DESC LIMIT 1)"]
        params: list[Any] = [normalized_import_id] if normalized_import_id else []
        if search:
            predicates.append("LOWER(c.canonical_name || ' ' || j.title || ' ' || j.location || ' ' || v.description || ' ' || v.payload_json) LIKE ?")
            params.append(f"%{str(search).casefold()}%")
        if source_id:
            predicates.append("o.target_id = ?")
            params.append(str(source_id))
        if location:
            predicates.append("LOWER(j.location) LIKE ?")
            params.append(f"%{str(location).casefold()}%")
        query = f"""
            SELECT j.canonical_job_id, j.company_id, c.canonical_name AS company,
                   c.provenance_url AS company_provenance_url, p.profile_json AS company_profile_json,
                   j.identity_key, j.title, j.location, j.canonical_url, j.lifecycle_state,
                   j.first_seen_at, j.last_seen_at, j.last_verified_at, j.current_version_id,
                   v.version_number, v.description, v.location AS version_location, v.apply_url,
                   v.source_observation_id, v.payload_json AS version_payload_json,
                   o.target_id AS source_id, o.external_job_id, o.original_url, o.source_ats,
                   o.observed_at, d.decision, d.reason_code, d.actor_user_id, d.created_at AS decision_at,
                   EXISTS (
                       SELECT 1 FROM acquisition_publication_jobs pj
                       JOIN acquisition_publication_head ph ON ph.publication_id=pj.publication_id AND ph.head_id=1
                       WHERE pj.canonical_job_id=j.canonical_job_id
                   ) AS is_live
            FROM job_source_cycle_observations o
            JOIN admin_job_imports i ON i.cycle_id=o.cycle_id
            JOIN canonical_jobs j ON j.canonical_job_id=o.canonical_job_id
            JOIN canonical_companies c ON c.company_id=j.company_id
            LEFT JOIN canonical_company_profiles p ON p.company_id=c.company_id
            LEFT JOIN job_posting_versions v ON v.version_id=j.current_version_id
            LEFT JOIN admin_job_review_decisions d
              ON d.import_id=i.import_id AND d.canonical_job_id=j.canonical_job_id
            WHERE {' AND '.join(predicates)}
            GROUP BY j.canonical_job_id, i.import_id
            ORDER BY COALESCE(v.created_at, o.observed_at) DESC, j.canonical_job_id
        """
        with self._connect() as connection:
            accepted_rows = connection.execute(query, tuple(params)).fetchall()
            rejection_predicates = ["i.import_id = ?"] if normalized_import_id else ["i.import_id = (SELECT import_id FROM admin_job_imports WHERE cycle_id=r.cycle_id ORDER BY created_at DESC LIMIT 1)"]
            rejection_params: list[Any] = [normalized_import_id] if normalized_import_id else []
            if search:
                rejection_predicates.append("LOWER(COALESCE(t.display_name, '') || ' ' || r.title || ' ' || r.reason_code) LIKE ?")
                rejection_params.append(f"%{str(search).casefold()}%")
            if source_id:
                rejection_predicates.append("r.target_id = ?")
                rejection_params.append(str(source_id))
            rejection_rows = connection.execute(
                f"""
                SELECT '' AS canonical_job_id, '' AS company_id, t.display_name AS company,
                       '' AS company_provenance_url, '' AS company_profile_json,
                       '' AS identity_key, r.title, '' AS location, '' AS canonical_url,
                       'rejected' AS lifecycle_state, r.observed_at AS first_seen_at,
                       r.observed_at AS last_seen_at, r.observed_at AS last_verified_at,
                       '' AS current_version_id, 0 AS version_number, '' AS description,
                       '' AS version_location, '' AS apply_url, '' AS source_observation_id,
                       r.detail_json, r.target_id AS source_id, r.external_job_id,
                       '' AS original_url, '' AS source_ats, r.observed_at, 'not_accepted' AS decision,
                       r.reason_code, '' AS actor_user_id, r.observed_at AS decision_at, 0 AS is_live
                FROM acquisition_job_rejections r
                JOIN admin_job_imports i ON i.cycle_id=r.cycle_id
                LEFT JOIN acquisition_targets t ON t.target_id=r.target_id
                WHERE {' AND '.join(rejection_predicates)}
                ORDER BY r.observed_at DESC, r.rejection_id
                """,
                tuple(rejection_params),
            ).fetchall()
        rows = [self._review_job_payload(row) for row in accepted_rows]
        rows.extend(self._review_job_payload(row, rejected=True) for row in rejection_rows)
        if missing:
            wanted = {item.strip().casefold() for item in str(missing).split(",") if item.strip()}
            rows = [
                row for row in rows
                if any(
                    (field == "description" and not str(row.get("description") or "").strip())
                    or (field == "location" and not str(row.get("location") or "").strip())
                    or (field in {"company", "company_information"} and not str(row.get("company_profile_json") or "").strip())
                    or (field in {"apply_url", "apply"} and not str(row.get("apply_url") or "").strip())
                    for field in wanted
                )
            ]
        if status and status != "all":
            rows = [row for row in rows if row.get("review_state") == status]
        start = max(0, int(offset))
        page = rows[start : start + max(1, min(200, int(limit)))]
        return {"jobs": page, "total": len(rows), "limit": max(1, int(limit)), "offset": start}

    @staticmethod
    def _inspection_value_present(value: Any) -> bool:
        if value is None or value == "":
            return False
        if isinstance(value, (list, tuple, set, dict)) and not value:
            return False
        if isinstance(value, Mapping) and str(value.get("state") or "").casefold() in {"unknown", "missing", "unavailable"}:
            return False
        return True

    @staticmethod
    def _inspection_value_state(value: Any) -> str:
        if value is None:
            return "null"
        if value == "":
            return "empty"
        if isinstance(value, list) and not value:
            return "empty_list"
        if isinstance(value, dict) and not value:
            return "empty_object"
        if isinstance(value, Mapping):
            explicit_state = str(value.get("state") or "").casefold()
            if explicit_state in {"unknown", "missing", "unavailable", "extraction_not_run", "conflict", "failed"}:
                return explicit_state
        return "present"

    @classmethod
    def _inspection_coverage(cls, values: Mapping[str, Any]) -> dict[str, Any]:
        missing = [key for key, value in values.items() if not cls._inspection_value_present(value)]
        total = len(values)
        present = total - len(missing)
        return {
            "present": present,
            "total": total,
            "missing_fields": missing,
            "field_states": {
                key: cls._inspection_value_state(value)
                for key, value in values.items()
            },
        }

    @staticmethod
    def _inspection_rows(rows: Iterable[Any], json_fields: Iterable[str] = ()) -> list[dict[str, Any]]:
        fields = tuple(json_fields)
        result: list[dict[str, Any]] = []
        for row in rows:
            item = _dict_row(row)
            for field in fields:
                decoded_key = field[:-5] if field.endswith("_json") else field
                item[decoded_key] = _decode(item.get(field), {} if field != "snapshot_json" else [])
            result.append(item)
        return result

    @staticmethod
    def _inspection_in_clause(column: str, values: Iterable[str]) -> tuple[str, tuple[str, ...]]:
        normalized = tuple(dict.fromkeys(str(value) for value in values if str(value).strip()))
        if not normalized:
            return "1=0", ()
        return f"{column} IN ({','.join('?' for _ in normalized)})", normalized

    def list_admin_job_inspections(
        self,
        *,
        search: str = "",
        function: str = "",
        subfunction: str = "",
        employment_type: str = "",
        workplace: str = "",
        location: str = "",
        language: str = "",
        seniority: str = "",
        source: str = "",
        freshness: str = "",
        completeness_state: str = "",
        warning_type: str = "",
        duplicate_state: str = "",
        application_method: str = "",
        publication_state: str = "",
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        """List real canonical jobs for the admin data inspector."""

        limit_value = max(1, min(200, int(limit)))
        offset_value = max(0, int(offset))
        normalized_search = " ".join(str(search or "").casefold().split())
        predicates = []
        params: list[Any] = []
        if normalized_search:
            predicates.append(
                "LOWER(j.canonical_job_id || ' ' || c.canonical_name || ' ' || j.title || ' ' || "
                "j.location || ' ' || COALESCE(o.target_id, '') || ' ' || COALESCE(v.payload_json, '')) LIKE ?"
            )
            params.append(f"%{normalized_search}%")
        for value, field_name in ((function, "runr_function"), (subfunction, "runr_subfunction"), (employment_type, "employment_type"), (workplace, "workplace_arrangement"), (seniority, "experience"), (language, "languages")):
            normalized_value = " ".join(str(value or "").casefold().split())
            if normalized_value:
                predicates.append(
                    "EXISTS (SELECT 1 FROM acquisition_field_provenance fp WHERE fp.entity_kind='job' AND fp.entity_id=j.canonical_job_id AND fp.field_name=? AND LOWER(fp.normalized_value_json) LIKE ?)"
                )
                params.extend([field_name, f"%{normalized_value}%"])
        if str(location or "").strip():
            predicates.append("LOWER(j.location) LIKE ?")
            params.append(f"%{' '.join(str(location).casefold().split())}%")
        if str(source or "").strip():
            predicates.append("LOWER(COALESCE(t.connector, o.source_ats, '')) = ?")
            params.append(str(source).casefold().strip())
        if str(application_method or "").strip():
            predicates.append("LOWER(COALESCE(json_extract(v.payload_json, '$.application_method'), '')) = ?")
            params.append(str(application_method).casefold().strip())
        if str(completeness_state or "").strip():
            predicates.append("EXISTS (SELECT 1 FROM acquisition_completeness_reports cr WHERE cr.entity_kind='job' AND cr.entity_id=j.canonical_job_id AND cr.state=?)")
            params.append(str(completeness_state).strip())
        if str(warning_type or "").strip():
            predicates.append("EXISTS (SELECT 1 FROM acquisition_quality_events qe WHERE qe.canonical_job_id=j.canonical_job_id AND qe.warning_code=?)")
            params.append(str(warning_type).strip())
        if str(duplicate_state or "").strip():
            predicates.append("EXISTS (SELECT 1 FROM acquisition_duplicate_members dm JOIN acquisition_duplicate_clusters dc ON dc.cluster_id=dm.cluster_id WHERE dm.canonical_job_id=j.canonical_job_id AND dc.state=?)")
            params.append(str(duplicate_state).strip())
        if str(publication_state or "").strip().casefold() in {"published", "live"}:
            predicates.append("EXISTS (SELECT 1 FROM acquisition_publication_jobs pj JOIN acquisition_publication_head ph ON ph.publication_id=pj.publication_id AND ph.head_id=1 WHERE pj.canonical_job_id=j.canonical_job_id)")
        elif str(publication_state or "").strip().casefold() in {"unpublished", "not_published"}:
            predicates.append("NOT EXISTS (SELECT 1 FROM acquisition_publication_jobs pj JOIN acquisition_publication_head ph ON ph.publication_id=pj.publication_id AND ph.head_id=1 WHERE pj.canonical_job_id=j.canonical_job_id)")
        if str(freshness or "").strip().casefold() in {"fresh", "recent"}:
            predicates.append("datetime(COALESCE(j.last_seen_at, o.observed_at)) >= datetime('now', '-7 days')")
        elif str(freshness or "").strip().casefold() in {"stale", "old"}:
            predicates.append("datetime(COALESCE(j.last_seen_at, o.observed_at)) < datetime('now', '-7 days')")
        where = f"WHERE {' AND '.join(predicates)}" if predicates else ""
        query = f"""
            SELECT j.canonical_job_id, j.company_id, c.canonical_name AS company,
                   j.title, j.location, j.canonical_url, j.lifecycle_state,
                   j.first_seen_at, j.last_seen_at, j.last_verified_at,
                   j.posting_anchor_at, j.posting_anchor_source, j.posting_anchor_precision,
                   j.current_version_id, j.identity_key, j.identity_signature,
                   v.version_number, v.description, v.apply_url, v.payload_json AS version_payload_json,
                   o.target_id AS source_id, o.external_job_id, o.source_ats,
                   o.original_url, o.observed_at, t.connector, t.provider,
                   COALESCE((
                       SELECT d.decision FROM admin_job_review_decisions d
                       WHERE d.canonical_job_id=j.canonical_job_id
                       ORDER BY d.created_at DESC LIMIT 1
                   ), '') AS review_decision,
                   EXISTS (
                       SELECT 1 FROM acquisition_publication_jobs pj
                       JOIN acquisition_publication_head ph
                         ON ph.publication_id=pj.publication_id AND ph.head_id=1
                       WHERE pj.canonical_job_id=j.canonical_job_id
                   ) AS is_live
            FROM canonical_jobs j
            JOIN canonical_companies c ON c.company_id=j.company_id
            LEFT JOIN job_posting_versions v ON v.version_id=j.current_version_id
            LEFT JOIN job_source_observations o ON o.observation_id=(
                SELECT latest.source_observation_id
                FROM job_posting_versions latest
                WHERE latest.version_id=j.current_version_id
            )
            LEFT JOIN acquisition_targets t ON t.target_id=o.target_id
            {where}
            ORDER BY COALESCE(v.created_at, j.last_seen_at) DESC, j.canonical_job_id
            LIMIT ? OFFSET ?
        """
        summary_query = f"""
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN json_extract(COALESCE(v.payload_json, '{{}}'), '$.application_destination.status') = 'verified' THEN 1 ELSE 0 END) AS apply_url_present,
                   SUM(CASE WHEN COALESCE(p.profile_json, '') = ''
                                  OR p.profile_json LIKE '%\"state\":\"unknown\"%'
                            THEN 1 ELSE 0 END) AS company_profiles_incomplete
            FROM canonical_jobs j
            JOIN canonical_companies c ON c.company_id=j.company_id
            LEFT JOIN job_posting_versions v ON v.version_id=j.current_version_id
            LEFT JOIN canonical_company_profiles p ON p.company_id=j.company_id
            LEFT JOIN job_source_observations o ON o.observation_id=(
                SELECT latest.source_observation_id
                FROM job_posting_versions latest
                WHERE latest.version_id=j.current_version_id
            )
            LEFT JOIN acquisition_targets t ON t.target_id=o.target_id
            {where}
        """
        with self._connect() as connection:
            rows = connection.execute(query, (*params, limit_value, offset_value)).fetchall()
            summary_row = connection.execute(summary_query, tuple(params)).fetchone()
        jobs: list[dict[str, Any]] = []
        for row in rows:
            item = _dict_row(row)
            version_payload = _decode(item.pop("version_payload_json", "{}"), {})
            if not isinstance(version_payload, Mapping):
                version_payload = {}
            decision = str(item.pop("review_decision") or "").strip()
            live = bool(int(item.pop("is_live") or 0))
            item["state"] = "Published" if live else (decision.replace("_", " ").title() if decision else "Review")
            destination = version_payload.get("application_destination") if isinstance(version_payload.get("application_destination"), Mapping) else {}
            item["application_method"] = version_payload.get("application_method") or "unknown"
            item["application_classification"] = destination.get("classification") or "unknown"
            item["apply_status"] = "present" if destination.get("status") == "verified" else ("unresolved" if destination else "missing")
            posting_anchor_at = str(item.get("posting_anchor_at") or item.get("first_seen_at") or "")
            item["posted_age_hours"] = posted_age_hours(posting_anchor_at)
            item["posting_age"] = {
                "anchor_at": posting_anchor_at or None,
                "anchor_source": item.get("posting_anchor_source") or "first_seen_at",
                "anchor_precision": item.get("posting_anchor_precision") or "capture_timestamp",
            }
            item["source"] = str(item.get("connector") or item.get("source_id") or "Unknown")
            item["freshness"] = item.get("last_seen_at") or item.get("observed_at") or None
            jobs.append(item)
        total = int(summary_row["total"] or 0) if summary_row is not None else 0
        apply_present = int(summary_row["apply_url_present"] or 0) if summary_row is not None else 0
        company_profiles_incomplete = int(summary_row["company_profiles_incomplete"] or 0) if summary_row is not None else 0
        return {
            "jobs": jobs,
            "total": total,
            "limit": limit_value,
            "offset": offset_value,
            "summary": {
                "catalog_records": total,
                "apply_url_present": apply_present,
                "apply_url_missing_or_invalid": max(0, total - apply_present),
                "company_profiles_incomplete": company_profiles_incomplete,
            },
        }

    def get_admin_job_inspection(
        self,
        canonical_job_id: str,
        *,
        include_history: bool = False,
        history_limit: int | None = None,
    ) -> dict[str, Any] | None:
        """Compose one admin-only inspection record from canonical and raw tables."""

        job_id = str(canonical_job_id or "").strip()
        if not job_id:
            return None
        history_limit_value = None if history_limit is None else max(1, min(500, int(history_limit)))
        with self._connect() as connection:
            base_row = connection.execute(
                """
                SELECT j.*, c.canonical_name AS company_name, c.entity_kind,
                       c.provenance_url AS company_provenance_url,
                       p.profile_json, p.logo_source_url, p.logo_verified_at,
                       v.version_id, v.version_number, v.content_hash,
                       v.description AS version_description, v.location AS version_location,
                       v.apply_url AS version_apply_url, v.source_observation_id,
                       v.payload_json AS version_payload_json, v.created_at AS version_created_at
                FROM canonical_jobs j
                JOIN canonical_companies c ON c.company_id=j.company_id
                LEFT JOIN canonical_company_profiles p ON p.company_id=c.company_id
                LEFT JOIN job_posting_versions v ON v.version_id=j.current_version_id
                WHERE j.canonical_job_id=?
                """,
                (job_id,),
            ).fetchone()
            if base_row is None:
                return None
            base = _dict_row(base_row)
            company_id = str(base.get("company_id") or "")
            observations = connection.execute(
                "SELECT * FROM job_source_observations WHERE canonical_job_id=? ORDER BY observed_at DESC, observation_id DESC",
                (job_id,),
            ).fetchall()
            versions = connection.execute(
                "SELECT * FROM job_posting_versions WHERE canonical_job_id=? ORDER BY version_number DESC, created_at DESC",
                (job_id,),
            ).fetchall()
            external_ids = connection.execute(
                "SELECT * FROM canonical_job_external_ids WHERE canonical_job_id=? ORDER BY source_id, external_job_id",
                (job_id,),
            ).fetchall()
            aliases = connection.execute(
                "SELECT * FROM canonical_job_url_aliases WHERE canonical_job_id=? ORDER BY created_at DESC, url",
                (job_id,),
            ).fetchall()
            relationships = connection.execute(
                "SELECT * FROM canonical_job_relationships WHERE canonical_job_id=? OR related_job_id=? ORDER BY created_at DESC",
                (job_id, job_id),
            ).fetchall()
            source_states = connection.execute(
                "SELECT * FROM job_source_states WHERE canonical_job_id=? ORDER BY updated_at DESC",
                (job_id,),
            ).fetchall()
            observation_ids = [str(row["observation_id"] or "") for row in observations]
            cycle_ids = [str(row["cycle_id"] or "") for row in observations]
            task_ids = [str(row["task_id"] or "") for row in observations]
            target_ids = [str(row["target_id"] or "") for row in observations]
            external_job_ids = [str(row["external_job_id"] or "") for row in observations]
            cycle_where, cycle_params = self._inspection_in_clause("cycle_id", cycle_ids)
            task_where, task_params = self._inspection_in_clause("task_id", task_ids)
            target_where, target_params = self._inspection_in_clause("target_id", target_ids)
            external_where, external_params = self._inspection_in_clause("external_job_id", external_job_ids)
            requests = connection.execute(
                f"SELECT * FROM acquisition_requests WHERE {cycle_where} OR {task_where} OR {target_where} ORDER BY started_at DESC, request_id DESC",
                (*cycle_params, *task_params, *target_params),
            ).fetchall()
            attempts = connection.execute(
                f"SELECT * FROM acquisition_target_attempts WHERE {cycle_where} OR {task_where} OR {target_where} ORDER BY started_at DESC, attempt_id DESC",
                (*cycle_params, *task_params, *target_params),
            ).fetchall()
            tasks = connection.execute(
                f"SELECT * FROM acquisition_tasks WHERE {cycle_where} OR {target_where} ORDER BY created_at DESC, task_id DESC",
                (*cycle_params, *target_params),
            ).fetchall()
            cycles = connection.execute(
                f"SELECT * FROM acquisition_cycles WHERE {cycle_where} ORDER BY scheduled_at DESC, cycle_id DESC",
                cycle_params,
            ).fetchall()
            targets = connection.execute(
                f"SELECT * FROM acquisition_targets WHERE {target_where} ORDER BY target_id",
                target_params,
            ).fetchall()
            rejections = connection.execute(
                f"SELECT * FROM acquisition_job_rejections WHERE {cycle_where} OR {target_where} OR {external_where} ORDER BY observed_at DESC, rejection_id DESC",
                (*cycle_params, *target_params, *external_params),
            ).fetchall()
            decisions = connection.execute(
                "SELECT * FROM admin_job_review_decisions WHERE canonical_job_id=? ORDER BY created_at DESC, decision_id DESC",
                (job_id,),
            ).fetchall()
            imports = connection.execute(
                f"SELECT * FROM admin_job_imports WHERE {cycle_where} ORDER BY created_at DESC, import_id DESC",
                cycle_params,
            ).fetchall()
            import_ids = [str(row["import_id"] or "") for row in imports]
            import_where, import_params = self._inspection_in_clause("import_id", import_ids)
            audit_events = connection.execute(
                f"SELECT * FROM admin_job_audit_events WHERE {import_where} ORDER BY created_at DESC, event_id DESC",
                import_params,
            ).fetchall()
            publication_rows = connection.execute(
                """
                SELECT p.*, h.head_id AS current_head
                FROM acquisition_publications p
                JOIN acquisition_publication_jobs pj ON pj.publication_id=p.publication_id
                LEFT JOIN acquisition_publication_head h ON h.publication_id=p.publication_id
                WHERE pj.canonical_job_id=?
                ORDER BY p.published_at DESC, p.publication_id DESC
                """,
                (job_id,),
            ).fetchall()
            observation_placeholders = ",".join("?" for _ in observation_ids) or "''"
            observation_relationships = connection.execute(
                f"SELECT * FROM job_source_observation_relationships WHERE observation_id IN ({observation_placeholders}) OR related_observation_id IN ({observation_placeholders}) ORDER BY created_at DESC",
                (*observation_ids, *observation_ids),
            ).fetchall() if observation_ids else []
            quality_events = connection.execute(
                "SELECT * FROM acquisition_quality_events WHERE canonical_job_id=? ORDER BY created_at DESC, event_id DESC",
                (job_id,),
            ).fetchall()
            version_quality = connection.execute(
                "SELECT * FROM acquisition_version_quality WHERE canonical_job_id=? ORDER BY calculated_at DESC, version_id DESC",
                (job_id,),
            ).fetchall()
            provenance_summary_rows = connection.execute(
                """
                SELECT entity_kind, field_name, COUNT(*) AS row_count,
                       COUNT(DISTINCT source_observation_id) AS source_observation_count,
                       MIN(observed_at) AS first_observed_at,
                       MAX(observed_at) AS last_observed_at
                FROM acquisition_field_provenance
                WHERE (entity_kind='job' AND entity_id=?)
                   OR (entity_kind='company' AND entity_id=?)
                GROUP BY entity_kind, field_name
                ORDER BY entity_kind, field_name
                """,
                (job_id, company_id),
            ).fetchall()
            if include_history:
                provenance_query = """
                    SELECT * FROM acquisition_field_provenance
                    WHERE (entity_kind='job' AND entity_id=?)
                       OR (entity_kind='company' AND entity_id=?)
                    ORDER BY observed_at DESC, entity_kind, field_name
                """
                provenance_params: tuple[Any, ...] = (job_id, company_id)
                if history_limit_value is not None:
                    provenance_query += " LIMIT ?"
                    provenance_params += (history_limit_value,)
                field_provenance = connection.execute(provenance_query, provenance_params).fetchall()
            else:
                field_provenance = []
            rule_outputs = connection.execute(
                "SELECT * FROM acquisition_rule_outputs WHERE (entity_kind='job' AND entity_id=?) ORDER BY created_at DESC",
                (job_id,),
            ).fetchall()
            company_urls = connection.execute(
                "SELECT * FROM canonical_company_urls WHERE company_id=? ORDER BY url_type, selected_primary DESC, updated_at DESC",
                (company_id,),
            ).fetchall()
            completeness_reports = connection.execute(
                "SELECT * FROM acquisition_completeness_reports WHERE entity_kind='job' AND entity_id=? ORDER BY calculated_at DESC",
                (job_id,),
            ).fetchall()
            duplicate_clusters = connection.execute(
                """
                SELECT c.*, m.canonical_job_id AS member_job_id, m.member_score, m.member_reasons_json
                FROM acquisition_duplicate_clusters c
                JOIN acquisition_duplicate_members m ON m.cluster_id=c.cluster_id
                WHERE m.canonical_job_id=?
                ORDER BY c.updated_at DESC
                """,
                (job_id,),
            ).fetchall()

        profile = _decode(base.get("profile_json"), {})
        profile_fields = profile.get("fields") if isinstance(profile, Mapping) else {}
        profile_fields = profile_fields if isinstance(profile_fields, Mapping) else {}
        company: dict[str, Any] = {
            "canonical_company_id": company_id,
            "name": base.get("company_name"),
            "entity_kind": base.get("entity_kind"),
            "provenance_url": base.get("company_provenance_url") or None,
            "profile_schema_version": profile.get("schema_version") if isinstance(profile, Mapping) else None,
            "profile_fields": dict(profile_fields),
        }
        for field in _COMPANY_PROFILE_FIELDS:
            value = profile_fields.get(field)
            company[field] = value.get("value") if isinstance(value, Mapping) else None
        company["logo_url"] = company.get("logo")

        current_payload = _decode(base.get("version_payload_json"), {})
        if not isinstance(current_payload, Mapping):
            current_payload = {}
        job: dict[str, Any] = dict(current_payload)
        job.update(
            {
                "canonical_job_id": job_id,
                "company_id": company_id,
                "company": base.get("company_name"),
                "title": base.get("title"),
                "location_raw": base.get("version_location") or base.get("location") or None,
                "canonical_url": base.get("canonical_url") or None,
                "lifecycle_state": base.get("lifecycle_state"),
                "first_seen_at": base.get("first_seen_at"),
                "last_seen_at": base.get("last_seen_at"),
                "last_verified_at": base.get("last_verified_at") or None,
                "current_version_id": base.get("current_version_id") or None,
                "posting_version": base.get("version_number"),
                "content_hash": base.get("content_hash") or None,
                "description": base.get("version_description") or current_payload.get("description") or None,
                "full_description": base.get("version_description") or current_payload.get("full_description") or None,
                "description_raw": current_payload.get("description_raw") or None,
                "description_html": current_payload.get("description_html") or None,
                "description_text": current_payload.get("description_text") or None,
                "apply_url": base.get("version_apply_url") or current_payload.get("apply_url") or None,
                "source_url": base.get("canonical_url") or None,
            }
        )

        target_items = self._inspection_rows(targets, ("config_json",))
        target_by_id = {str(item.get("target_id") or ""): item for item in target_items}
        connector = str((target_items[0] if target_items else {}).get("connector") or "").casefold()
        if not connector and observations:
            connector = str(observations[0]["source_ats"] or "").casefold()
        target = target_items[0] if target_items else {}
        normalized_current = normalize_job_for_ingestion(current_payload, target)
        job["application_destination"] = normalized_current.get("application_destination") or {}
        job["application_method"] = normalized_current.get("application_method") or "unknown"
        job["application_url"] = normalized_current.get("application_url") or ""
        job["job_detail_url"] = normalized_current.get("job_detail_url") or job.get("canonical_url") or ""
        job["normalized_source_metadata"] = normalized_current.get("normalized_source_metadata") or {}
        job["source_timestamps"] = normalized_current.get("source_timestamps") or {}
        if isinstance(job["normalized_source_metadata"], Mapping):
            job["posted_at"] = (((job["normalized_source_metadata"].get("fields") or {}).get("posted_at") or {}).get("value"))
        job["quality_warnings"] = normalized_current.get("quality_warnings") or []
        posting_anchor_at = str(base.get("posting_anchor_at") or base.get("first_seen_at") or "").strip()
        posting_anchor_source = str(base.get("posting_anchor_source") or "first_seen_at").strip()
        posting_anchor_precision = str(base.get("posting_anchor_precision") or "capture_timestamp").strip()
        job["posted_at"] = posting_anchor_at or None
        job["posted_age_hours"] = posted_age_hours(posting_anchor_at)
        job["posting_age"] = {
            "anchor_at": posting_anchor_at or None,
            "anchor_source": posting_anchor_source,
            "anchor_precision": posting_anchor_precision,
            "repost_safe": True,
        }
        profile_website = str(company.get("website") or "")
        company_hosts = {hostname_for_url(profile_website)} if profile_website else set()
        target_hosts = {
            hostname_for_url(str(target.get(key) or ""))
            for key in ("canonical_target_url", "request_url", "provenance_url")
            if hostname_for_url(str(target.get(key) or ""))
        }
        ats_suffixes = {"greenhouse.io", "lever.co", "workdayjobs.com", "smartrecruiters.com", "personio.com", "recruitee.com", "ashbyhq.com"}
        portal_hosts = {"linkedin.com", "indeed.com", "glassdoor.com", "stepstone.de", "ziprecruiter.com", "monster.com", "careerbuilder.com"}
        source_urls = {str(base.get("canonical_url") or "").strip()}
        source_urls.update(str(row["original_url"] or "").strip() for row in observations)
        source_urls.update(str(row["url"] or "").strip() for row in aliases)
        candidates: list[dict[str, Any]] = []
        seen_candidates: set[str] = set()

        def add_candidate(value: Any, source: str, evidence: str, path: str = "") -> None:
            url = str(value or "").strip()
            if not url or not urlsplit(url).scheme.casefold() in {"http", "https"} or url in seen_candidates:
                return
            seen_candidates.add(url)
            host = hostname_for_url(url)
            url_type = classify_job_url(
                url,
                target={**target, "official_employer_hosts": list(company_hosts | target_hosts)},
                source_ats=connector,
            )
            classification = {
                "employer_application": "external_employer",
                "ats_application": "external_ats",
                "employer_job_detail": "listing_fallback",
                "ats_job_detail": "listing_fallback",
                "careers_index": "listing_fallback",
                "search_results": "listing_fallback",
                "portal_listing": "listing_fallback",
            }.get(url_type, "unknown")
            candidates.append(
                {
                    "url": url,
                    "source": source,
                    "path": path or None,
                    "classification": classification,
                    "url_type": url_type,
                    "verified_direct": url_type in DIRECT_APPLICATION_CLASSIFICATIONS,
                    "evidence": [evidence] if evidence else [],
                }
            )

        def walk(value: Any, path: str = "") -> None:
            if isinstance(value, Mapping):
                for key, child in value.items():
                    child_path = f"{path}.{key}" if path else str(key)
                    key_text = str(key).casefold()
                    if isinstance(child, str) and ("url" in key_text or "link" in key_text or key_text in {"href", "hostedurl", "absolute_url"}):
                        if not any(token in key_text for token in ("logo", "image", "website", "linkedin")):
                            add_candidate(child, str(key), f"raw_payload:{child_path}", child_path)
                    walk(child, child_path)
            elif isinstance(value, list):
                for index, child in enumerate(value):
                    walk(child, f"{path}[{index}]")

        add_candidate(base.get("canonical_url"), "canonical_url", "canonical_job.canonical_url")
        for row in observations:
            add_candidate(row["original_url"], "original_url", f"source_observation:{row['observation_id']}")
            add_candidate(row["apply_url"], "apply_url", f"source_observation:{row['observation_id']}")
            walk(_decode(row["payload_json"], {}), f"source_observation:{row['observation_id']}.payload")
        for row in versions:
            add_candidate(row["apply_url"], "apply_url", f"posting_version:{row['version_id']}")
            walk(_decode(row["payload_json"], {}), f"posting_version:{row['version_id']}.payload")
        for row in aliases:
            add_candidate(row["url"], "url_alias", f"url_alias:{row['alias_id']}")

        stored_apply = str(job.get("apply_url") or "").strip()
        direct_candidates = [item for item in candidates if item.get("verified_direct")]
        selected_apply = next((item for item in direct_candidates if item["url"] == stored_apply), None)
        selected_apply = selected_apply or (direct_candidates[0] if direct_candidates else None)
        audit_rows = self._inspection_rows(audit_events, ("payload_json",))
        resolution_audits = [item for item in audit_rows if isinstance(item.get("payload"), Mapping) and item["payload"].get("action") == "resolve_apply_url"]
        if selected_apply is not None:
            source_verified = bool(current_payload.get("employer_verified")) or connector in {"greenhouse", "lever"}
            apply_status = "verified" if source_verified and selected_apply["url"] == stored_apply else "unverified"
            apply_classification = selected_apply["classification"]
            resolved_url = selected_apply["url"]
            user_facing_url = resolved_url if apply_status == "verified" else None
            apply_evidence = list(selected_apply.get("evidence") or [])
            if source_verified:
                apply_evidence.append("phase_b_official_apply_destination_gate")
        elif candidates:
            apply_status = "unresolved"
            apply_classification = candidates[0]["classification"]
            resolved_url = None
            user_facing_url = candidates[0].get("url")
            apply_evidence = ["Only a job-detail, listing, portal, or unclassified URL candidate was found; it is not a verified direct-apply destination."]
        else:
            apply_status = "missing"
            apply_classification = "unknown"
            resolved_url = None
            user_facing_url = None
            apply_evidence = ["No application URL candidate was stored by the source."]
        apply_url = {
            "source_url": next(iter(source_urls - {""}), None),
            "candidate_urls": candidates,
            "resolved_url": resolved_url,
            "user_facing_url": user_facing_url,
            "status": apply_status,
            "classification": apply_classification,
            "url_type": (selected_apply or (candidates[0] if candidates else {})).get("url_type", "unknown"),
            "application_method": job.get("application_method") or "unknown",
            "warnings": list(dict.fromkeys(job.get("quality_warnings") or [])),
            "verified_at": (resolution_audits[0].get("created_at") if resolution_audits else (base.get("last_verified_at") or None)) if apply_status == "verified" else None,
            "evidence": list(dict.fromkeys(apply_evidence)),
        }

        observation_payloads = self._inspection_rows(observations, ("payload_json", "raw_payload_json"))
        version_payloads = self._inspection_rows(versions, ("payload_json",))
        request_payloads = self._inspection_rows(requests, ("detail_json",))
        rejection_payloads = self._inspection_rows(rejections, ("detail_json",))
        decision_payloads = self._inspection_rows(decisions)
        publication_payloads = self._inspection_rows(publication_rows, ("snapshot_json",))
        cycle_payloads = self._inspection_rows(cycles)
        task_payloads = self._inspection_rows(tasks)
        attempt_payloads = self._inspection_rows(attempts)
        audit_payloads = audit_rows
        import_payloads = self._inspection_rows(imports, ("source_ids_json", "scope_json", "plan_json"))
        source_state_payloads = self._inspection_rows(source_states)
        alias_payloads = self._inspection_rows(aliases)
        external_id_payloads = self._inspection_rows(external_ids)
        relationship_payloads = self._inspection_rows(relationships)
        observation_relationship_payloads = self._inspection_rows(observation_relationships)
        quality_event_payloads = self._inspection_rows(quality_events, ("details_json",))
        version_quality_payloads = [
            {**_dict_row(row), "report": _decode(row["report_json"], {})}
            for row in version_quality
        ]
        provenance_payloads = self._inspection_rows(field_provenance, ("raw_value_json", "normalized_value_json", "evidence_json"))
        provenance_summary: dict[str, Any] = {
            "included": bool(include_history),
            "limited": bool(include_history and history_limit_value is not None),
            "row_limit": history_limit_value,
            "rows": 0,
            "by_entity": {},
        }
        for row in provenance_summary_rows:
            entity_kind = str(row["entity_kind"] or "unknown")
            entity_summary = provenance_summary["by_entity"].setdefault(
                entity_kind,
                {
                    "rows": 0,
                    "source_observations": 0,
                    "first_observed_at": row["first_observed_at"],
                    "last_observed_at": row["last_observed_at"],
                    "fields": {},
                },
            )
            row_count = int(row["row_count"] or 0)
            entity_summary["rows"] += row_count
            entity_summary["source_observations"] = max(
                entity_summary["source_observations"],
                int(row["source_observation_count"] or 0),
            )
            entity_summary["first_observed_at"] = min(
                value for value in (
                    entity_summary["first_observed_at"],
                    row["first_observed_at"],
                ) if value
            )
            entity_summary["last_observed_at"] = max(
                value for value in (
                    entity_summary["last_observed_at"],
                    row["last_observed_at"],
                ) if value
            )
            entity_summary["fields"][str(row["field_name"] or "unknown")] = row_count
            provenance_summary["rows"] += row_count
        provenance_summary["omitted_from_default_response"] = not include_history
        rule_output_payloads = self._inspection_rows(rule_outputs, ("output_json",))
        company_url_payloads = self._inspection_rows(company_urls)
        company["urls"] = company_url_payloads
        company_provenance = [item for item in provenance_payloads if item.get("entity_kind") == "company"]
        job_provenance = [item for item in provenance_payloads if item.get("entity_kind") == "job"]
        if include_history:
            company["field_provenance"] = company_provenance
            job["field_provenance"] = job_provenance
        else:
            company["field_provenance_summary"] = provenance_summary["by_entity"].get("company", {"rows": 0, "fields": {}})
            job["field_provenance_summary"] = provenance_summary["by_entity"].get("job", {"rows": 0, "fields": {}})
        job["rule_outputs"] = rule_output_payloads
        completeness_payloads = [
            {**_dict_row(row), "report": _decode(row["report_json"], {})}
            for row in completeness_reports
        ]
        duplicate_payloads = self._inspection_rows(duplicate_clusters, ("reasons_json", "review_history_json", "member_reasons_json"))

        latest_decision = decision_payloads[0] if decision_payloads else {}
        current_publication = next((item for item in publication_payloads if item.get("current_head")), None)
        admin = {
            "canonical_job_id": job_id,
            "canonical_company_id": company_id,
            "external_source_job_ids": external_id_payloads,
            "target_id": str(target.get("target_id") or (target_ids[0] if target_ids else "")) or None,
            "connector": connector or None,
            "provider": target.get("provider") or None,
            "source_observation_ids": observation_ids,
            "original_urls": list(dict.fromkeys(str(row["original_url"] or "") for row in observations if str(row["original_url"] or ""))),
            "first_seen_at": base.get("first_seen_at"),
            "last_seen_at": base.get("last_seen_at"),
            "last_verified_at": base.get("last_verified_at") or None,
            "posting_age_anchor_at": posting_anchor_at or None,
            "posting_age_anchor_source": posting_anchor_source,
            "posting_age_anchor_precision": posting_anchor_precision,
            "posting_version_id": base.get("current_version_id") or None,
            "posting_version": base.get("version_number"),
            "content_hash": base.get("content_hash") or None,
            "acquisition_cycle_ids": cycle_ids,
            "acquisition_task_ids": task_ids,
            "acquisition_attempt_ids": [str(item.get("attempt_id") or "") for item in attempt_payloads],
            "acquisition_request_ids": [str(item.get("request_id") or "") for item in request_payloads],
            "request_count": len(request_payloads),
            "scrapeops_credits_estimated": sum(int(item.get("credits_estimated") or 0) for item in request_payloads),
            "scrapeops_credits_actual": sum(int(item.get("credits_actual") or 0) for item in request_payloads),
            "deduplication": {
                "identity_key": base.get("identity_key"),
                "identity_signature": base.get("identity_signature") or None,
                "result": "canonical",
                "relationship_count": len(relationship_payloads),
            },
            "review": latest_decision or None,
            "review_state": latest_decision.get("decision") or ("already_live" if current_publication else "needs_review"),
            "publication": current_publication,
            "publication_status": current_publication.get("status") if current_publication else None,
            "rejection_count": len(rejection_payloads),
        }

        raw = {
            "source_observations": observation_payloads,
            "posting_versions": version_payloads,
            "company_profile": profile if profile else None,
            "acquisition_cycles": cycle_payloads,
            "acquisition_tasks": task_payloads,
            "acquisition_attempts": attempt_payloads,
            "acquisition_requests": request_payloads,
            "rejections": rejection_payloads,
            "review_decisions": decision_payloads,
            "publication": current_publication,
            "publications": publication_payloads,
            "audit_events": audit_payloads,
            "imports": import_payloads,
            "targets": target_items,
            "source_states": source_state_payloads,
            "external_ids": external_id_payloads,
            "url_aliases": alias_payloads,
            "relationships": relationship_payloads,
            "observation_relationships": observation_relationship_payloads,
            "quality_events": quality_event_payloads,
            "version_quality": version_quality_payloads,
            "field_provenance": provenance_payloads if include_history else provenance_summary,
            "field_provenance_summary": provenance_summary,
            "rule_outputs": rule_output_payloads,
            "company_urls": company_url_payloads,
            "completeness_reports": completeness_payloads,
            "duplicate_clusters": duplicate_payloads,
        }
        job_fields = {
            key: job.get(key)
            for key in ("canonical_job_id", "company_id", "title", "company", "location_raw", "description", "posted_at", "apply_url", "source_url")
        }
        company_fields = {
            key: company.get(key)
            for key in ("canonical_company_id", "name", "website", "careers_page", "industry", "company_size", "headquarters", "founded_year", "company_stage", "funding_stage", "total_funding", "funding_year", "leadership_type", "benefits", "sponsorship", "logo_url")
        }
        admin_fields = {
            key: admin.get(key)
            for key in ("canonical_job_id", "canonical_company_id", "target_id", "connector", "provider", "source_observation_ids", "posting_version_id", "content_hash", "first_seen_at", "last_seen_at", "review_state", "publication_status")
        }
        source_fields = {
            "target_id": admin.get("target_id"),
            "source_observation_ids": observation_ids,
            "external_job_id": external_job_ids[0] if external_job_ids else "",
        }
        coverage = completeness_rules(job=job, company=company, source=source_fields, admin=admin)
        for category in ("job", "company", "source", "admin"):
            if category in coverage.get("categories", {}):
                coverage[category] = coverage["categories"][category]
        coverage["overall_percent"] = round(
            100 * int(coverage["overall"]["present"])
            / max(1, int(coverage["overall"]["total"])),
        )
        coverage["critical_checks"] = [
            {
                "name": item["name"].replace("_", " ").title(),
                "status": "pass" if item["status"] == "pass" else "warning",
                "detail": "Rule passed" if item["status"] == "pass" else "Report-only quality warning",
                "blocking": False,
            }
            for item in coverage.get("all_rules", [])
        ]
        return {
            "job": job,
            "company": company,
            "admin": admin,
            "completeness": coverage,
            "apply_url": apply_url,
            "raw": raw,
        }

    def list_admin_duplicate_clusters(self, *, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT c.*, m.canonical_job_id, m.member_score, m.member_reasons_json,
                       j.title, j.location, co.canonical_name AS company
                FROM acquisition_duplicate_clusters c
                JOIN acquisition_duplicate_members m ON m.cluster_id=c.cluster_id
                LEFT JOIN canonical_jobs j ON j.canonical_job_id=m.canonical_job_id
                LEFT JOIN canonical_companies co ON co.company_id=j.company_id
                ORDER BY c.updated_at DESC, c.cluster_id, m.canonical_job_id
                LIMIT ?
                """,
                (max(1, min(500, int(limit))),),
            ).fetchall()
        grouped: dict[str, dict[str, Any]] = {}
        for row in rows:
            item = _dict_row(row)
            cluster_id = str(item.pop("cluster_id"))
            member = {
                key: item.pop(key)
                for key in ("canonical_job_id", "member_score", "member_reasons_json", "title", "location", "company")
                if key in item
            }
            member["member_reasons"] = _decode(member.pop("member_reasons_json", "[]"), [])
            cluster = grouped.setdefault(cluster_id, {"cluster_id": cluster_id, **item, "members": []})
            cluster["reasons"] = _decode(cluster.pop("reasons_json", "[]"), [])
            cluster["review_history"] = _decode(cluster.pop("review_history_json", "[]"), [])
            cluster["members"].append(member)
        result = list(grouped.values())
        if result:
            cluster_ids = [str(item.get("cluster_id") or "") for item in result]
            placeholders = ",".join("?" for _ in cluster_ids)
            with self._connect() as connection:
                decision_rows = connection.execute(
                    f"SELECT * FROM acquisition_duplicate_decisions WHERE cluster_id IN ({placeholders}) ORDER BY created_at, decision_id",
                    tuple(cluster_ids),
                ).fetchall()
            decisions_by_cluster: dict[str, list[dict[str, Any]]] = {}
            for row in decision_rows:
                decision = _dict_row(row)
                decision["evidence"] = _decode(decision.pop("evidence_json", "{}"), {})
                decision["affected_ids"] = _decode(decision.pop("affected_ids_json", "[]"), [])
                decisions_by_cluster.setdefault(str(decision.get("cluster_id") or ""), []).append(decision)
            for item in result:
                item["decision_history"] = decisions_by_cluster.get(str(item.get("cluster_id") or ""), [])
                item["current_decision"] = item["decision_history"][-1] if item["decision_history"] else None
        return result

    def record_admin_duplicate_decision(
        self,
        cluster_id: str,
        *,
        decision: str,
        actor_user_id: str,
        reason: str,
        evidence: Mapping[str, Any],
        affected_ids: Iterable[str] | None = None,
        rule_version: str = "",
        merge_plan: Mapping[str, Any] | None = None,
        split_plan: Mapping[str, Any] | None = None,
        undo_plan: Mapping[str, Any] | None = None,
        supersedes_decision_id: str = "",
    ) -> dict[str, Any]:
        """Append an explicit duplicate annotation without merging or publishing.

        The decision table is an immutable event log.  The existing cluster row
        is only a current-state projection; members and all source/canonical
        records are intentionally untouched.
        """

        cluster_id = str(cluster_id or "").strip()
        target = str(decision or "").strip().casefold()
        if not cluster_id or not target:
            raise ValueError("cluster_id and decision are required")
        if not isinstance(evidence, Mapping) or not evidence:
            raise ValueError("evidence must be a non-empty object")
        if any(str(key).casefold() in {"raw_payload", "source_raw_payload", "payload_json"} for key in evidence):
            raise ValueError("raw payloads are not accepted in duplicate decisions")
        allowed = {"candidate", "confirmed_duplicate", "distinct", "ignored", "merged", "split", "undone"}
        if target not in allowed:
            raise ValueError(f"unsupported duplicate decision: {target}")
        now = utc_now_iso()
        with self._connect() as connection:
            cluster = connection.execute(
                "SELECT * FROM acquisition_duplicate_clusters WHERE cluster_id=?",
                (cluster_id,),
            ).fetchone()
            if cluster is None:
                raise KeyError(f"Duplicate cluster '{cluster_id}' not found.")
            members = connection.execute(
                "SELECT canonical_job_id FROM acquisition_duplicate_members WHERE cluster_id=? ORDER BY canonical_job_id",
                (cluster_id,),
            ).fetchall()
            member_ids = [str(row["canonical_job_id"] or "") for row in members if row["canonical_job_id"]]
            ids = [str(item).strip() for item in (affected_ids or member_ids) if str(item).strip()]
            if set(ids) != set(member_ids) and member_ids:
                raise ValueError("affected_ids must match the cluster members")
            previous = connection.execute(
                "SELECT * FROM acquisition_duplicate_decisions WHERE cluster_id=? ORDER BY created_at DESC, decision_id DESC LIMIT 1",
                (cluster_id,),
            ).fetchone()
            current_state = str((previous["decision"] if previous is not None else cluster["state"]) or "candidate").casefold()
            from backend.application.duplicate_decisions import ALLOWED_TRANSITIONS

            if target != "candidate" and target not in ALLOWED_TRANSITIONS.get(current_state, frozenset()):
                raise ValueError(f"cannot transition duplicate cluster from {current_state} to {target}")
            if target == "merged" and not isinstance(merge_plan, Mapping):
                raise ValueError("merged requires merge_plan; no merge was performed")
            if target == "split" and not isinstance(split_plan, Mapping):
                raise ValueError("split requires split_plan; no split was performed")
            decision_id = f"duplicate_decision_{uuid4().hex}"
            event = {
                "event_id": decision_id,
                "cluster_id": cluster_id,
                "from_state": current_state,
                "to_state": target,
                "actor": str(actor_user_id or ""),
                "reason": str(reason or ""),
                "evidence": dict(evidence),
                "affected_ids": ids,
                "rule_version": str(rule_version or UNIFIED_RULE_VERSION),
                "recorded_at": now,
                "merge_plan": dict(merge_plan) if isinstance(merge_plan, Mapping) else None,
                "split_plan": dict(split_plan) if isinstance(split_plan, Mapping) else None,
                "undo_plan": dict(undo_plan) if isinstance(undo_plan, Mapping) else None,
                "automatic_merge": False,
                "automatic_publish": False,
            }
            connection.execute(
                """
                INSERT INTO acquisition_duplicate_decisions (
                    decision_id, cluster_id, decision, actor_user_id, reason,
                    evidence_json, affected_ids_json, rule_version,
                    supersedes_decision_id, undone_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision_id, cluster_id, target, str(actor_user_id or ""), str(reason or ""),
                    _json(event), _json(ids), str(rule_version or UNIFIED_RULE_VERSION),
                    str(supersedes_decision_id or (previous["decision_id"] if previous is not None else "")),
                    now if target == "undone" else "", now,
                ),
            )
            history = _decode(cluster["review_history_json"], [])
            if not isinstance(history, list):
                history = []
            history.append(event)
            connection.execute(
                """
                UPDATE acquisition_duplicate_clusters
                SET state=?, review_history_json=?, rule_version=?, updated_at=?
                WHERE cluster_id=?
                """,
                (target, _json(history), str(rule_version or UNIFIED_RULE_VERSION), now, cluster_id),
            )
            rows = connection.execute(
                "SELECT * FROM acquisition_duplicate_decisions WHERE cluster_id=? ORDER BY created_at, decision_id",
                (cluster_id,),
            ).fetchall()
        events = [_dict_row(row) for row in rows]
        for item in events:
            item["evidence"] = _decode(item.pop("evidence_json", "{}"), {})
            item["affected_ids"] = _decode(item.pop("affected_ids_json", "[]"), [])
        return {
            "cluster_id": cluster_id,
            "decision": event,
            "history": events,
            "automatic_merge": False,
            "automatic_publish": False,
        }

    def undo_admin_duplicate_decision(
        self,
        cluster_id: str,
        *,
        actor_user_id: str,
        reason: str,
        evidence: Mapping[str, Any],
        rule_version: str = "",
    ) -> dict[str, Any]:
        with self._connect() as connection:
            prior = connection.execute(
                "SELECT decision_id, affected_ids_json FROM acquisition_duplicate_decisions WHERE cluster_id=? ORDER BY created_at DESC, decision_id DESC LIMIT 1",
                (str(cluster_id),),
            ).fetchone()
        if prior is None:
            raise ValueError("duplicate cluster has no decision to undo")
        return self.record_admin_duplicate_decision(
            cluster_id,
            decision="undone",
            actor_user_id=actor_user_id,
            reason=reason,
            evidence=evidence,
            affected_ids=_decode(prior["affected_ids_json"], []),
            rule_version=rule_version,
            undo_plan={
                "undo_of_decision_id": str(prior["decision_id"]),
                "preserve_source_observations": True,
                "preserve_posting_versions": True,
                "preserve_provenance": True,
                "automatic_merge": False,
                "automatic_publish": False,
            },
            supersedes_decision_id=str(prior["decision_id"]),
        )

    def list_admin_companies(
        self,
        *,
        limit: int = 100,
        search: str = "",
        entity_kind: str = "",
        profile_status: str = "",
        url_type: str = "",
        url_lifecycle: str = "",
    ) -> list[dict[str, Any]]:
        normalized = " ".join(str(search or "").casefold().split())
        conditions: list[str] = []
        params_list: list[Any] = []
        if normalized:
            conditions.append("LOWER(c.canonical_name || ' ' || COALESCE(c.provenance_url, '')) LIKE ?")
            params_list.append(f"%{normalized}%")
        if entity_kind:
            conditions.append("c.entity_kind=?")
            params_list.append(canonical_entity_kind(entity_kind))
        if profile_status:
            conditions.append("COALESCE(p.profile_status, 'absent')=?")
            params_list.append(canonical_profile_status(profile_status))
        if url_type:
            conditions.append(
                "(EXISTS (SELECT 1 FROM canonical_company_urls u WHERE u.company_id=c.company_id AND u.url_type=?) "
                "OR EXISTS (SELECT 1 FROM canonical_company_url_occurrences o WHERE o.company_id=c.company_id AND o.url_type=?))"
            )
            params_list.extend((canonical_url_type(url_type), canonical_url_type(url_type)))
        if url_lifecycle:
            lifecycle = canonical_url_lifecycle(url_lifecycle)
            conditions.append(
                "(EXISTS (SELECT 1 FROM canonical_company_urls u WHERE u.company_id=c.company_id AND u.url_lifecycle=?) "
                "OR EXISTS (SELECT 1 FROM canonical_company_url_occurrences o WHERE o.company_id=c.company_id AND o.url_lifecycle=?))"
            )
            params_list.extend((lifecycle, lifecycle))
        predicate = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        with self._connect() as connection:
            rows = connection.execute(
                f"""
                SELECT c.*, p.profile_json, p.profile_status, p.logo_source_url, p.logo_verified_at,
                       (SELECT COUNT(*) FROM canonical_jobs j WHERE j.company_id=c.company_id) AS job_count
                FROM canonical_companies c
                LEFT JOIN canonical_company_profiles p ON p.company_id=c.company_id
                {predicate}
                ORDER BY c.canonical_name LIMIT ?
                """,
                (*params_list, max(1, min(500, int(limit)))),
            ).fetchall()
            company_ids = [str(row["company_id"]) for row in rows]
            urls = []
            if company_ids:
                placeholders = ",".join("?" for _ in company_ids)
                urls = connection.execute(
                    f"SELECT * FROM canonical_company_urls WHERE company_id IN ({placeholders}) ORDER BY company_id, url_type, updated_at DESC",
                    tuple(company_ids),
                ).fetchall()
        urls_by_company: dict[str, list[dict[str, Any]]] = {}
        for row in urls:
            urls_by_company.setdefault(str(row["company_id"]), []).append(_dict_row(row))
        result = []
        for row in rows:
            item = _dict_row(row)
            item["profile"] = _decode(item.pop("profile_json", "{}"), {})
            item["profile_status"] = canonical_profile_status(item.get("profile_status"))
            item["urls"] = urls_by_company.get(str(item["company_id"]), [])
            result.append(item)
        return result

    def sync_company_site_inventory(
        self,
        entries: Iterable[Mapping[str, Any]],
        *,
        checked_in_path: str = "",
        import_id: str = "",
    ) -> dict[str, Any]:
        """Materialize checked-in employer career sites as canonical companies.

        The inventory is durable evidence, not a job observation.  A stable
        hostname identity is used when available; existing companies are only
        reused when that hostname is already linked to exactly one employer.
        This keeps same-name employers from being silently merged.
        """

        rows = [dict(item) for item in entries if isinstance(item, Mapping)]
        now = utc_now_iso()
        source_path = str(checked_in_path or "company_site_inventory")
        stable_import_id = str(import_id or f"company-site-inventory:{now[:10]}")

        # Keep remote Turso write transactions bounded.  A full inventory can
        # contain thousands of companies and each entry may create identity,
        # evidence, URL, and occurrence rows.  Committing smaller batches
        # lets the admin catalog become visible incrementally and avoids
        # holding the shared database write lock for the entire import.
        batch_size = 200
        if len(rows) > batch_size:
            aggregate = {
                "status": "completed",
                "import_id": stable_import_id,
                "source_path": source_path,
                "entries_received": len(rows),
                "companies_created": 0,
                "companies_reused": 0,
                "urls_persisted": 0,
                "duplicates_skipped": 0,
                "invalid_entries": 0,
            }
            for offset in range(0, len(rows), batch_size):
                partial = self.sync_company_site_inventory(
                    rows[offset : offset + batch_size],
                    checked_in_path=source_path,
                    import_id=stable_import_id,
                )
                for key in (
                    "companies_created",
                    "companies_reused",
                    "urls_persisted",
                    "duplicates_skipped",
                    "invalid_entries",
                ):
                    aggregate[key] += int(partial.get(key) or 0)
            return aggregate

        def write(connection) -> dict[str, Any]:
            result = {
                "status": "completed",
                "import_id": stable_import_id,
                "source_path": source_path,
                "entries_received": len(rows),
                "companies_created": 0,
                "companies_reused": 0,
                "urls_persisted": 0,
                "duplicates_skipped": 0,
                "invalid_entries": 0,
            }
            employer_rows = connection.execute(
                """
                SELECT c.company_id, c.provenance_url, u.canonical_url
                FROM canonical_companies c
                LEFT JOIN canonical_company_urls u ON u.company_id=c.company_id
                WHERE c.entity_kind='employer'
                """
            ).fetchall()
            domain_to_company: dict[str, str | None] = {}
            for row in employer_rows:
                company_id = str(row["company_id"] or "")
                candidate_urls = (str(row["provenance_url"] or ""), str(row["canonical_url"] or ""))
                for candidate_url in candidate_urls:
                    host = (urlsplit(candidate_url).hostname or "").casefold().removeprefix("www.")
                    if not host:
                        continue
                    if host in domain_to_company and domain_to_company[host] != company_id:
                        domain_to_company[host] = None
                    else:
                        domain_to_company[host] = company_id
            identity_rows = connection.execute(
                "SELECT identity_key, company_id FROM company_identity_keys"
            ).fetchall()
            identity_to_company = {
                str(identity["identity_key"] or ""): str(identity["company_id"] or "")
                for identity in identity_rows
                if str(identity["identity_key"] or "") and str(identity["company_id"] or "")
            }
            for identity in identity_rows:
                host = str(identity["identity_key"] or "")[len("domain:"):].casefold().removeprefix("www.")
                company_id = str(identity["company_id"] or "")
                if str(identity["identity_key"] or "").startswith("domain:") and host:
                    if host in domain_to_company and domain_to_company[host] not in {company_id, None}:
                        domain_to_company[host] = None
                    else:
                        domain_to_company[host] = company_id
            alias_owners = {
                str(alias["alias_key"] or ""): str(alias["company_id"] or "")
                for alias in connection.execute("SELECT alias_key, company_id FROM canonical_company_aliases").fetchall()
                if str(alias["alias_key"] or "")
            }
            persisted_urls = {
                (str(url["company_id"] or ""), str(url["url_type"] or ""), str(url["canonical_url"] or ""))
                for url in connection.execute(
                    "SELECT company_id, url_type, canonical_url FROM canonical_company_urls"
                ).fetchall()
            }
            primary_urls = {
                (str(url["company_id"] or ""), str(url["url_type"] or ""))
                for url in connection.execute(
                    "SELECT company_id, url_type FROM canonical_company_urls WHERE selected_primary=1"
                ).fetchall()
            }
            evidence_keys = {
                (str(item["company_id"] or ""), str(item["identity_key"] or ""), str(item["evidence_url"] or ""))
                for item in connection.execute(
                    "SELECT company_id, identity_key, evidence_url FROM company_identity_evidence WHERE evidence_type='company_site_inventory'"
                ).fetchall()
            }
            new_companies: list[tuple[Any, ...]] = []
            new_identities: list[tuple[Any, ...]] = []
            new_aliases: list[tuple[Any, ...]] = []
            new_evidence: list[tuple[Any, ...]] = []
            new_urls: list[tuple[Any, ...]] = []
            new_occurrences: list[tuple[Any, ...]] = []
            for entry in rows:
                name = " ".join(str(entry.get("company_name") or "").split()).strip()
                original_url, canonical_url, structural_reason = structural_url(entry.get("url") or "")
                host = (urlsplit(canonical_url).hostname or "").casefold().removeprefix("www.") if canonical_url else ""
                if not name or not canonical_url or not host:
                    result["invalid_entries"] += 1
                    continue
                identity_key = f"domain:{host}" if host not in domain_to_company or domain_to_company.get(host) is not None else f"inventory_url:{canonical_url}"
                company_id = str(identity_to_company.get(identity_key) or domain_to_company.get(host) or "")
                if not company_id:
                    company_id = f"canonical_company_{uuid4().hex}"
                    new_companies.append((company_id, name, "employer", canonical_url, now, now))
                    new_identities.append(
                        (
                            identity_key,
                            company_id,
                            "inventory_domain" if identity_key.startswith("domain:") else "inventory_url",
                            "company_site_inventory",
                            _json({"url": canonical_url, "source": source_path}),
                            now,
                            now,
                        )
                    )
                    result["companies_created"] += 1
                    identity_to_company[identity_key] = company_id
                    if identity_key.startswith("domain:"):
                        domain_to_company[host] = company_id
                else:
                    result["companies_reused"] += 1
                alias_key = company_name_key(name)
                if alias_key and alias_key not in alias_owners:
                    new_aliases.append(
                        (
                            f"company_alias_{uuid4().hex}",
                            company_id,
                            alias_key,
                            name,
                            "company_site_inventory",
                            "verified",
                            now,
                            now,
                        )
                    )
                    alias_owners[alias_key] = company_id
                evidence_key = (company_id, identity_key, canonical_url)
                if evidence_key not in evidence_keys:
                    new_evidence.append(
                        (
                            f"company_identity_evidence_{uuid4().hex}",
                            company_id,
                            name,
                            name_key(name),
                            identity_key,
                            "",
                            "",
                            "company_site_inventory",
                            canonical_url,
                            _json({"url": canonical_url, "source": source_path}),
                            1.0,
                            "linked",
                            0,
                            now,
                        )
                    )
                    evidence_keys.add(evidence_key)
                url_key = (company_id, "careers", canonical_url)
                if url_key in persisted_urls:
                    result["duplicates_skipped"] += 1
                    continue
                company_url_id = f"company_url_{uuid4().hex}"
                selected_primary = (company_id, "careers") not in primary_urls
                new_urls.append(
                    (
                        company_url_id,
                        company_id,
                        "careers",
                        original_url,
                        canonical_url,
                        "company_site_inventory",
                        "",
                        now,
                        now,
                        "not_validated",
                        "",
                        int(selected_primary),
                        "company_identity_v1",
                        now,
                        now,
                        "configured_official",
                        str(structural_reason or ""),
                        "",
                        1,
                        "",
                    )
                )
                new_occurrences.append(
                    (
                        f"company_url_occurrence_{uuid4().hex}",
                        company_id,
                        "careers",
                        original_url,
                        canonical_url,
                        "configured_official",
                        "company_site_inventory",
                        "",
                        "",
                        stable_import_id,
                        source_path,
                        company_url_id,
                        _json({"company_name": name, "hostname": host}),
                        str(structural_reason or ""),
                        "",
                        now,
                    )
                )
                persisted_urls.add(url_key)
                if selected_primary:
                    primary_urls.add((company_id, "careers"))
                result["urls_persisted"] += 1
            if new_companies:
                connection.executemany(
                    "INSERT INTO canonical_companies (company_id, canonical_name, entity_kind, provenance_url, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                    new_companies,
                )
            if new_identities:
                connection.executemany(
                    "INSERT OR IGNORE INTO company_identity_keys (identity_key, company_id, identity_type, source, evidence_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    new_identities,
                )
            if new_aliases:
                connection.executemany(
                    "INSERT OR IGNORE INTO canonical_company_aliases (alias_id, company_id, alias_key, alias_display, source, confidence, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    new_aliases,
                )
            if new_evidence:
                connection.executemany(
                    "INSERT INTO company_identity_evidence (evidence_id, company_id, observed_name, normalized_name, identity_key, target_id, source_observation_id, evidence_type, evidence_url, evidence_json, confidence, link_state, review_required, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    new_evidence,
                )
            if new_urls:
                connection.executemany(
                    """
                    INSERT INTO canonical_company_urls (
                        company_url_id, company_id, url_type, url, canonical_url, source,
                        source_observation_id, first_seen_at, last_seen_at, validation_status,
                        redirect_target, selected_primary, rule_version, created_at, updated_at,
                        url_lifecycle, validation_reason, ignored_reason, occurrence_count, source_target_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    new_urls,
                )
            if new_occurrences:
                connection.executemany(
                    """
                    INSERT INTO canonical_company_url_occurrences (
                        occurrence_id, company_id, url_type, url, canonical_url, url_lifecycle,
                        source, source_observation_id, target_id, import_id, checked_in_path,
                        persisted_company_url_id, evidence_json, validation_reason, ignored_reason, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    new_occurrences,
                )
            return result

        return self._run_transaction(write)

    def apply_company_identity_crosswalk(
        self,
        *,
        mapping_by_identity: Mapping[str, str],
        merge_receipts: Iterable[Mapping[str, Any]] = (),
        canonical_rows: Iterable[Mapping[str, Any]] = (),
        provenance: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Persist a reviewed crosswalk and repoint mutable company state.

        Source observations, identity evidence, and URL occurrences are
        append-only historical evidence and are deliberately not rewritten.
        Their company IDs remain resolvable through
        ``company_identity_crosswalk``.  Mutable projections are repointed in
        one transaction and loser records remain explicitly quarantined until
        a later retention decision.
        """

        mapping = {
            str(key).strip(): str(value).strip()
            for key, value in mapping_by_identity.items()
            if str(key).strip() and str(value).strip()
        }
        receipts = [dict(item) for item in merge_receipts if isinstance(item, Mapping)]
        registry_rows = [dict(item) for item in canonical_rows if isinstance(item, Mapping)]
        now = utc_now_iso()
        source_provenance = dict(provenance or {})

        def table_exists(connection, table: str) -> bool:
            return connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone() is not None

        def columns(connection, table: str) -> set[str]:
            return {str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})").fetchall()}

        def count_company(connection, company_id: str) -> dict[str, int]:
            result: dict[str, int] = {}
            for table in (
                "canonical_jobs", "canonical_company_profiles", "canonical_company_urls",
                "company_identity_keys", "company_identity_evidence",
                "canonical_company_url_occurrences", "company_logo_enrichments",
                "company_enrichment_targets", "company_enrichment_attempts",
            ):
                if not table_exists(connection, table):
                    continue
                table_columns = columns(connection, table)
                column = "company_id" if "company_id" in table_columns else ""
                if column:
                    result[table] = int(connection.execute(
                        f"SELECT COUNT(*) FROM {table} WHERE {column}=?", (company_id,)
                    ).fetchone()[0])
            return result

        def merge(connection) -> dict[str, Any]:
            # One network request per identity made a 17k-company registry take
            # tens of minutes before publication even created its cycle. Keep
            # the same transaction, but bound SQL parameters and round trips.
            crosswalk_parameters = []
            for identity_key, winner_company_id in sorted(mapping.items()):
                identity_type = identity_key.split(":", 1)[0] or "external"
                crosswalk_id = "company_crosswalk_" + hashlib.sha256(identity_key.encode("utf-8")).hexdigest()[:24]
                crosswalk_parameters.append((crosswalk_id, identity_key, winner_company_id, identity_type,
                                             _json(source_provenance), now, now))
            for offset in range(0, len(crosswalk_parameters), 100):
                batch = crosswalk_parameters[offset:offset + 100]
                connection.execute(
                    """
                    INSERT INTO company_identity_crosswalk (
                        crosswalk_id, source_identity_key, winner_company_id,
                        identity_type, provenance_json, created_at, updated_at
                    ) VALUES """ + ",".join(["(?, ?, ?, ?, ?, ?, ?)"] * len(batch)) + """
                    ON CONFLICT(source_identity_key) DO UPDATE SET
                        winner_company_id=excluded.winner_company_id,
                        identity_type=excluded.identity_type,
                        provenance_json=excluded.provenance_json,
                        updated_at=excluded.updated_at
                    """,
                    tuple(value for row in batch for value in row),
                )

            # Create IDs allocated by the registry crosswalk before repointing
            # jobs or enrichment projections to them.
            rows_by_id: dict[str, Mapping[str, Any]] = {}
            for row in registry_rows:
                company_id = str(row.get("canonical_CompanyID") or row.get("canonical_company_id") or "").strip()
                if company_id and company_id not in rows_by_id:
                    rows_by_id[company_id] = row
            company_ids = list(rows_by_id)
            for offset in range(0, len(company_ids), 100):
                batch_ids = company_ids[offset:offset + 100]
                existing = {str(row[0]) for row in connection.execute(
                    "SELECT company_id FROM canonical_companies WHERE company_id IN (" +
                    ",".join(["?"] * len(batch_ids)) + ")", tuple(batch_ids)
                ).fetchall()}
                parameters = []
                for company_id in batch_ids:
                    if company_id in existing:
                        continue
                    row = rows_by_id[company_id]
                    name = " ".join(str(row.get("company_name") or "Unknown employer").split()).strip() or "Unknown employer"
                    parameters.append((company_id, name, str(row.get("website_url") or row.get("linkedin_company_url") or ""), now, now))
                if not parameters:
                    continue
                connection.execute(
                    """
                    INSERT INTO canonical_companies (
                        company_id, canonical_name, entity_kind, provenance_url, created_at, updated_at
                    ) VALUES """ + ",".join(["(?, ?, 'employer', ?, ?, ?)"] * len(parameters)),
                    tuple(value for row in parameters for value in row),
                )

            merged: list[dict[str, Any]] = []
            for receipt in receipts:
                winner = str(receipt.get("winner_company_id") or "").strip()
                loser = str(receipt.get("loser_company_id") or "").strip()
                if not winner or not loser or winner == loser:
                    continue
                before = count_company(connection, loser)
                loser_company = connection.execute(
                    "SELECT canonical_name, provenance_url FROM canonical_companies WHERE company_id=?",
                    (loser,),
                ).fetchone()

                # These tables are mutable projections.  They are handled
                # explicitly where a uniqueness conflict needs a deterministic
                # winner; immutable source evidence is intentionally absent.
                if table_exists(connection, "canonical_jobs"):
                    connection.execute("UPDATE canonical_jobs SET company_id=? WHERE company_id=?", (winner, loser))
                if table_exists(connection, "company_enrichment_targets"):
                    if connection.execute("SELECT 1 FROM company_enrichment_targets WHERE company_id=?", (winner,)).fetchone():
                        connection.execute("DELETE FROM company_enrichment_targets WHERE company_id=?", (loser,))
                    else:
                        connection.execute("UPDATE company_enrichment_targets SET company_id=? WHERE company_id=?", (winner, loser))
                if table_exists(connection, "company_link_candidates"):
                    connection.execute("UPDATE company_link_candidates SET candidate_company_id=? WHERE candidate_company_id=?", (winner, loser))
                if table_exists(connection, "acquisition_quality_events"):
                    connection.execute("UPDATE acquisition_quality_events SET company_id=? WHERE company_id=?", (winner, loser))

                if table_exists(connection, "canonical_company_profiles"):
                    loser_profile = connection.execute(
                        "SELECT profile_json, logo_object_key, logo_source_url, logo_content_hash, logo_content_type, logo_verified_at FROM canonical_company_profiles WHERE company_id=?",
                        (loser,),
                    ).fetchone()
                    winner_profile = connection.execute(
                        "SELECT profile_json, logo_object_key, logo_source_url, logo_content_hash, logo_content_type, logo_verified_at FROM canonical_company_profiles WHERE company_id=?",
                        (winner,),
                    ).fetchone()
                    if loser_profile and not winner_profile:
                        connection.execute("UPDATE canonical_company_profiles SET company_id=?, updated_at=? WHERE company_id=?", (winner, now, loser))
                    elif loser_profile and winner_profile:
                        loser_json = _decode(loser_profile[0], {})
                        winner_json = _decode(winner_profile[0], {})
                        if isinstance(loser_json, Mapping) and isinstance(winner_json, Mapping):
                            merged_profile = dict(loser_json)
                            merged_profile.update(dict(winner_json))
                            connection.execute(
                                "UPDATE canonical_company_profiles SET profile_json=?, logo_object_key=?, logo_source_url=?, logo_content_hash=?, logo_content_type=?, logo_verified_at=?, updated_at=? WHERE company_id=?",
                                (_json(merged_profile), str(winner_profile[1] or loser_profile[1] or ""), str(winner_profile[2] or loser_profile[2] or ""), str(winner_profile[3] or loser_profile[3] or ""), str(winner_profile[4] or loser_profile[4] or ""), str(winner_profile[5] or loser_profile[5] or ""), now, winner),
                            )
                        connection.execute("DELETE FROM canonical_company_profiles WHERE company_id=?", (loser,))

                if table_exists(connection, "company_identity_keys"):
                    for row in connection.execute("SELECT identity_key FROM company_identity_keys WHERE company_id=?", (loser,)).fetchall():
                        identity_key = str(row[0] or "")
                        if connection.execute("SELECT 1 FROM company_identity_keys WHERE identity_key=? AND company_id=?", (identity_key, winner)).fetchone():
                            connection.execute("DELETE FROM company_identity_keys WHERE identity_key=? AND company_id=?", (identity_key, loser))
                        else:
                            connection.execute("UPDATE company_identity_keys SET company_id=?, updated_at=? WHERE identity_key=?", (winner, now, identity_key))

                if table_exists(connection, "canonical_company_aliases"):
                    for row in connection.execute("SELECT alias_id, alias_key FROM canonical_company_aliases WHERE company_id=?", (loser,)).fetchall():
                        if connection.execute("SELECT 1 FROM canonical_company_aliases WHERE alias_key=? AND company_id=?", (row[1], winner)).fetchone():
                            connection.execute("DELETE FROM canonical_company_aliases WHERE alias_id=?", (row[0],))
                        else:
                            connection.execute("UPDATE canonical_company_aliases SET company_id=?, updated_at=? WHERE alias_id=?", (winner, now, row[0]))

                if table_exists(connection, "canonical_company_urls"):
                    for row in connection.execute("SELECT company_url_id, url_type, canonical_url FROM canonical_company_urls WHERE company_id=?", (loser,)).fetchall():
                        if connection.execute("SELECT 1 FROM canonical_company_urls WHERE company_id=? AND url_type=? AND canonical_url=?", (winner, row[1], row[2])).fetchone():
                            connection.execute("DELETE FROM canonical_company_urls WHERE company_url_id=?", (row[0],))
                        else:
                            connection.execute("UPDATE canonical_company_urls SET company_id=?, updated_at=? WHERE company_url_id=?", (winner, now, row[0]))

                # Preserve the loser's display name as explicit alias evidence
                # before removing the duplicate company row itself.
                if loser_company is not None and table_exists(connection, "canonical_company_aliases"):
                    loser_name = str(loser_company[0] or "").strip()
                    if loser_name:
                        alias_key = f"merged-company:{loser}"
                        connection.execute(
                            """
                            INSERT OR IGNORE INTO canonical_company_aliases (
                                alias_id, company_id, alias_key, alias_display, source,
                                confidence, created_at, updated_at
                            ) VALUES (?, ?, ?, ?, 'company_identity_crosswalk', 'verified', ?, ?)
                            """,
                            (f"company_alias_{hashlib.sha256(alias_key.encode('utf-8')).hexdigest()[:24]}", winner, alias_key, loser_name, now, now),
                        )

                for table, unique_columns in (
                    ("company_enrichment_attempts", ("cycle_key",)),
                    ("company_logo_enrichments", ("provider", "content_hash", "rule_version")),
                ):
                    if not table_exists(connection, table):
                        continue
                    table_columns = columns(connection, table)
                    if "company_id" not in table_columns or not all(column in table_columns for column in unique_columns):
                        continue
                    id_column = "attempt_id" if "attempt_id" in table_columns else "logo_enrichment_id"
                    for row in connection.execute(f"SELECT {id_column}, {', '.join(unique_columns)} FROM {table} WHERE company_id=?", (loser,)).fetchall():
                        predicates = " AND ".join(f"{column}=?" for column in unique_columns)
                        values = tuple(row[index + 1] for index in range(len(unique_columns)))
                        if connection.execute(f"SELECT 1 FROM {table} WHERE company_id=? AND {predicates}", (winner, *values)).fetchone():
                            connection.execute(f"DELETE FROM {table} WHERE {id_column}=?", (row[0],))
                        else:
                            connection.execute(f"UPDATE {table} SET company_id=? WHERE {id_column}=?", (winner, row[0]))

                # All mutable dependents now point at the winner. Immutable
                # source evidence keeps the old ID and is resolved through the
                # durable crosswalk, so only the duplicate company row is
                # removed here.
                connection.execute("DELETE FROM canonical_companies WHERE company_id=?", (loser,))
                after = count_company(connection, loser)
                receipt_id = str(receipt.get("receipt_id") or f"company_merge_{hashlib.sha256(f'{loser}:{winner}'.encode('utf-8')).hexdigest()[:24]}")
                connection.execute(
                    """
                    INSERT INTO company_merge_receipts (
                        receipt_id, winner_company_id, loser_company_id, basis,
                        before_counts_json, after_counts_json, provenance_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(loser_company_id, winner_company_id) DO UPDATE SET
                        basis=excluded.basis, before_counts_json=excluded.before_counts_json,
                        after_counts_json=excluded.after_counts_json, provenance_json=excluded.provenance_json
                    """,
                    (receipt_id, winner, loser, str(receipt.get("basis") or "strong_identity_crosswalk"),
                     _json(before), _json(after), _json({**source_provenance, "identity_keys": receipt.get("identity_keys") or [receipt.get("identity_key", "")]}), now),
                )
                merged.append({"winner_company_id": winner, "loser_company_id": loser, "before": before, "after": after})

            return {
                "status": "completed",
                "crosswalk_rows": len(mapping),
                "merge_receipts": len(merged),
                "merged": merged,
            }

        return self._run_transaction(merge)

    def get_admin_company_detail(self, company_id: str) -> dict[str, Any] | None:
        company_id = str(company_id or "").strip()
        if not company_id:
            return None
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT c.*, p.profile_json, p.profile_status, p.logo_source_url, p.logo_verified_at,
                       (SELECT COUNT(*) FROM canonical_jobs j WHERE j.company_id=c.company_id) AS job_count
                FROM canonical_companies c
                LEFT JOIN canonical_company_profiles p ON p.company_id=c.company_id
                WHERE c.company_id=?
                """,
                (company_id,),
            ).fetchone()
            if row is None:
                return None
            urls = connection.execute(
                "SELECT * FROM canonical_company_urls WHERE company_id=? ORDER BY url_type, selected_primary DESC, updated_at DESC",
                (company_id,),
            ).fetchall()
            occurrences = connection.execute(
                "SELECT * FROM canonical_company_url_occurrences WHERE company_id=? ORDER BY created_at DESC, occurrence_id DESC",
                (company_id,),
            ).fetchall()
            identity_evidence = connection.execute(
                "SELECT * FROM company_identity_evidence WHERE company_id=? ORDER BY created_at DESC, evidence_id DESC",
                (company_id,),
            ).fetchall()
            link_candidates = connection.execute(
                "SELECT * FROM company_link_candidates WHERE candidate_company_id=? ORDER BY created_at DESC, candidate_id DESC",
                (company_id,),
            ).fetchall()
            logos = connection.execute(
                "SELECT * FROM company_logo_enrichments WHERE company_id=? ORDER BY updated_at DESC",
                (company_id,),
            ).fetchall()
        result = _dict_row(row)
        result["profile"] = _decode(result.pop("profile_json", "{}"), {})
        result["profile_status"] = canonical_profile_status(result.get("profile_status"))
        result["urls"] = [_dict_row(item) for item in urls]
        result["url_occurrences"] = [_json_row(item, ("evidence_json",)) for item in occurrences]
        result["identity_evidence"] = [_json_row(item, ("evidence_json",)) for item in identity_evidence]
        result["link_candidates"] = [_json_row(item, ("evidence_json",)) for item in link_candidates]
        result["logo_enrichments"] = []
        for item in logos:
            value = _dict_row(item)
            value["terms_metadata"] = _decode(value.pop("terms_metadata_json", "{}"), {})
            value["provenance"] = _decode(value.pop("provenance_json", "{}"), {})
            result["logo_enrichments"].append(value)
        return result

    def list_admin_company_urls(
        self,
        company_id: str,
        *,
        url_type: str = "",
        url_lifecycle: str = "",
        include_occurrences: bool = True,
        limit: int = 500,
    ) -> dict[str, Any] | None:
        company_id = str(company_id or "").strip()
        if not company_id:
            return None
        conditions = ["company_id=?"]
        params: list[Any] = [company_id]
        if url_type:
            conditions.append("url_type=?")
            params.append(canonical_url_type(url_type))
        if url_lifecycle:
            conditions.append("url_lifecycle=?")
            params.append(canonical_url_lifecycle(url_lifecycle))
        with self._connect() as connection:
            company = connection.execute(
                "SELECT company_id, canonical_name, entity_kind FROM canonical_companies WHERE company_id=?",
                (company_id,),
            ).fetchone()
            if company is None:
                return None
            urls = connection.execute(
                f"SELECT * FROM canonical_company_urls WHERE {' AND '.join(conditions)} ORDER BY url_type, selected_primary DESC, updated_at DESC LIMIT ?",
                (*params, max(1, min(1000, int(limit)))),
            ).fetchall()
            occurrences = []
            if include_occurrences:
                occurrence_conditions = ["company_id=?"]
                occurrence_params: list[Any] = [company_id]
                if url_type:
                    occurrence_conditions.append("url_type=?")
                    occurrence_params.append(canonical_url_type(url_type))
                if url_lifecycle:
                    occurrence_conditions.append("url_lifecycle=?")
                    occurrence_params.append(canonical_url_lifecycle(url_lifecycle))
                occurrences = connection.execute(
                    f"SELECT * FROM canonical_company_url_occurrences WHERE {' AND '.join(occurrence_conditions)} ORDER BY created_at DESC, occurrence_id DESC LIMIT ?",
                    (*occurrence_params, max(1, min(2000, int(limit)))),
                ).fetchall()
        return {
            "company": _dict_row(company),
            "urls": [_dict_row(row) for row in urls],
            "occurrences": [_json_row(row, ("evidence_json",)) for row in occurrences],
            "read_only": True,
        }

    def get_admin_company_url_reconciliation(
        self,
        *,
        checked_in_urls: Iterable[Mapping[str, Any]] = (),
        imported_urls: Iterable[Mapping[str, Any]] = (),
    ) -> dict[str, Any]:
        with self._connect() as connection:
            persisted_rows = connection.execute(
                "SELECT company_id, url_type, url, canonical_url, url_lifecycle, validation_status, validation_reason, occurrence_count FROM canonical_company_urls ORDER BY company_id, url_type, canonical_url"
            ).fetchall()
            occurrence_rows = connection.execute(
                "SELECT company_id, url_type, url, canonical_url, url_lifecycle, source, source_observation_id, import_id, checked_in_path, persisted_company_url_id, evidence_json, validation_reason, ignored_reason, created_at FROM canonical_company_url_occurrences ORDER BY created_at, occurrence_id"
            ).fetchall()
        imported = list(imported_urls) or [_json_row(row, ("evidence_json",)) for row in occurrence_rows]
        report = build_url_reconciliation_report(
            checked_in_urls=checked_in_urls,
            imported_urls=imported,
            persisted_urls=[_dict_row(row) for row in persisted_rows],
        )
        report["source"] = "canonical_company_url_occurrences"
        report["occurrence_count"] = len(occurrence_rows)
        return report

    def record_admin_company_link_candidate(
        self,
        *,
        observed_name: str,
        candidate_company_ids: Iterable[str] = (),
        target_id: str = "",
        identity_key: str = "",
        source_observation_id: str = "",
        evidence: Iterable[Mapping[str, Any]] = (),
    ) -> dict[str, Any]:
        observed_name = str(observed_name or "").strip()
        candidate_ids = [str(value).strip() for value in candidate_company_ids if str(value).strip()]
        evidence_rows = [dict(item) for item in evidence if isinstance(item, Mapping)]
        with self._connect() as connection:
            if candidate_ids:
                placeholders = ",".join("?" for _ in candidate_ids)
                rows = connection.execute(
                    f"SELECT c.company_id, c.canonical_name, c.entity_kind, k.identity_key FROM canonical_companies c LEFT JOIN company_identity_keys k ON k.company_id=c.company_id WHERE c.company_id IN ({placeholders}) ORDER BY c.company_id",
                    tuple(candidate_ids),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT c.company_id, c.canonical_name, c.entity_kind, k.identity_key FROM canonical_companies c LEFT JOIN company_identity_keys k ON k.company_id=c.company_id WHERE LOWER(c.canonical_name)=LOWER(?) ORDER BY c.company_id",
                    (observed_name,),
                ).fetchall()
            candidate_rows = [_dict_row(row) for row in rows]
            decision = classify_company_link(
                observed_name,
                candidate_rows,
                identity_key=str(identity_key or ""),
                target_id=str(target_id or ""),
                evidence=evidence_rows,
            )
            now = utc_now_iso()
            stored = []
            for candidate in candidate_rows or [{"company_id": ""}]:
                candidate_id = str(candidate.get("company_id") or "")
                connection.execute(
                    """
                    INSERT INTO company_link_candidates (
                        candidate_id, observed_name, normalized_name, candidate_company_id,
                        target_id, source_observation_id, decision, confidence, review_required,
                        evidence_json, reason, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"company_link_candidate_{uuid4().hex}", observed_name, name_key(observed_name), candidate_id,
                        str(target_id or ""), str(source_observation_id or ""), decision.decision, decision.confidence,
                        int(decision.review_required), _json({"evidence": evidence_rows, "candidate": candidate}),
                        decision.reason, now,
                    ),
                )
                if candidate_id:
                    self._record_company_identity_evidence(
                        connection,
                        company_id=candidate_id,
                        observed_name=observed_name,
                        identity_key=identity_key,
                        target_id=target_id,
                        source_observation_id=source_observation_id,
                        evidence_type="candidate_link",
                        evidence=dict(candidate=candidate, evidence=evidence_rows),
                        confidence=decision.confidence,
                        link_state=decision.decision,
                        review_required=decision.review_required,
                        now=now,
                    )
                stored.append({"company_id": candidate_id, "decision": decision.as_dict()})
        return {
            "observed_name": observed_name,
            "decision": decision.as_dict(),
            "candidates": stored,
            "evidence": evidence_rows,
            "read_only": False,
        }

    def record_connector_capability_snapshot(self, snapshot: Mapping[str, Any]) -> dict[str, Any]:
        snapshot_id = str(snapshot.get("snapshot_id") or f"capability_{uuid4().hex}")
        now = utc_now_iso()
        connector = str(snapshot.get("connector") or "").strip()
        if not connector:
            raise ValueError("connector is required")
        with self._connect() as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO acquisition_connector_capability_snapshots (
                    snapshot_id, connector, target_id, capability_json,
                    raw_retention_json, observed_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot_id, connector, str(snapshot.get("target_id") or ""),
                    _json({
                        **dict(snapshot.get("capabilities") or snapshot.get("capability") or {}),
                        "_state": str(snapshot.get("state") or "disabled"),
                        "_production_registered": bool(snapshot.get("production_registered", False)),
                        "_failure_policy": str(snapshot.get("failure_policy") or "report_only"),
                        "_request_limits": dict(snapshot.get("request_limits") or {}),
                        "_retry_policy": dict(snapshot.get("retry_policy") or {}),
                    }),
                    _json(snapshot.get("raw_retention") or snapshot.get("retention") or {}),
                    str(snapshot.get("observed_at") or now), now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM acquisition_connector_capability_snapshots WHERE snapshot_id=?",
                (snapshot_id,),
            ).fetchone()
        result = _dict_row(row) if row is not None else dict(snapshot)
        result["capabilities"] = _decode(result.pop("capability_json", "{}"), {})
        capability_metadata = result["capabilities"]
        if isinstance(capability_metadata, Mapping):
            result["state"] = capability_metadata.get("_state") or "disabled"
            result["production_registered"] = bool(capability_metadata.get("_production_registered"))
            result["failure_policy"] = capability_metadata.get("_failure_policy") or "report_only"
            result["request_limits"] = capability_metadata.get("_request_limits") or {}
            result["retry_policy"] = capability_metadata.get("_retry_policy") or {}
        result["raw_retention"] = _decode(result.pop("raw_retention_json", "{}"), {})
        return result

    def list_admin_connector_capabilities(self, *, limit: int = 200) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM acquisition_connector_capability_snapshots ORDER BY observed_at DESC, connector LIMIT ?",
                (max(1, min(1000, int(limit))),),
            ).fetchall()
        result = []
        for row in rows:
            item = _dict_row(row)
            item["capabilities"] = _decode(item.pop("capability_json", "{}"), {})
            item["raw_retention"] = _decode(item.pop("raw_retention_json", "{}"), {})
            metadata = item["capabilities"]
            if isinstance(metadata, Mapping):
                item["state"] = metadata.get("_state") or "disabled"
                item["production_registered"] = bool(metadata.get("_production_registered"))
                item["failure_policy"] = metadata.get("_failure_policy") or "report_only"
                item["request_limits"] = metadata.get("_request_limits") or {}
                item["retry_policy"] = metadata.get("_retry_policy") or {}
            result.append(item)
        latest: dict[tuple[str, str], dict[str, Any]] = {}
        for item in result:
            latest[(str(item.get("connector") or ""), str(item.get("target_id") or ""))] = item
        return list(latest.values())

    def get_admin_rules_coverage(self) -> dict[str, Any]:
        with self._connect() as connection:
            field_rows = connection.execute(
                "SELECT entity_kind, field_name, state, COUNT(*) AS count FROM acquisition_field_provenance GROUP BY entity_kind, field_name, state ORDER BY entity_kind, field_name, state"
            ).fetchall()
            stage_rows = connection.execute(
                "SELECT stage_name, status, COUNT(*) AS count FROM acquisition_stage_results GROUP BY stage_name, status ORDER BY stage_name, status"
            ).fetchall()
            completeness = connection.execute(
                "SELECT state, COUNT(*) AS count FROM acquisition_completeness_reports GROUP BY state ORDER BY state"
            ).fetchall()
            warning_rows = connection.execute(
                "SELECT warning_code, severity, COUNT(*) AS count FROM acquisition_quality_events GROUP BY warning_code, severity ORDER BY warning_code, severity"
            ).fetchall()
        return {
            "rule_version": UNIFIED_RULE_VERSION,
            "field_states": [_dict_row(row) for row in field_rows],
            "stage_states": [_dict_row(row) for row in stage_rows],
            "completeness_states": [_dict_row(row) for row in completeness],
            "warnings": [_dict_row(row) for row in warning_rows],
            "report_only": True,
        }

    def list_admin_reprocessing_runs(self, *, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM acquisition_reprocessing_runs ORDER BY created_at DESC LIMIT ?",
                (max(1, min(200, int(limit))),),
            ).fetchall()
        result = []
        for row in rows:
            item = _dict_row(row)
            for key in ("environment_json", "scope_json", "plan_json", "checkpoint_json", "counts_json", "backup_json", "error_json"):
                item[key[:-5]] = _decode(item.pop(key, "{}"), {})
            result.append(item)
        return result

    def get_admin_publication_read_model(self) -> dict[str, Any]:
        with self._connect() as connection:
            counts = connection.execute("SELECT status, COUNT(*) AS count FROM acquisition_publications GROUP BY status ORDER BY status").fetchall()
            head = connection.execute(
                "SELECT h.*, p.* FROM acquisition_publication_head h LEFT JOIN acquisition_publications p ON p.publication_id=h.publication_id WHERE h.head_id=1"
            ).fetchone()
            jobs = connection.execute(
                "SELECT COUNT(*) AS count FROM acquisition_publication_jobs pj JOIN acquisition_publication_head h ON h.publication_id=pj.publication_id AND h.head_id=1"
            ).fetchone()
            history = connection.execute(
                "SELECT * FROM acquisition_publications ORDER BY published_at DESC, publication_id DESC"
            ).fetchall()
            audit = connection.execute(
                "SELECT * FROM publication_audit_events ORDER BY created_at DESC, event_id DESC LIMIT 500"
            ).fetchall()
            existing_ids = {str(row["publication_id"] or "") for row in history}
        publication_history = [
            self._publication_read_model(
                _dict_row(row),
                previous_exists=str(row["previous_publication_id"] or "") in existing_ids,
            )
            for row in history
        ]
        current = None
        if head is not None and head["publication_id"]:
            current_id = str(head["publication_id"])
            current = next((item for item in publication_history if item["publication_id"] == current_id), None)
        audit_events = []
        for row in audit:
            item = _dict_row(row)
            item["payload"] = _decode(item.pop("payload_json", "{}"), {})
            audit_events.append(item)
        return {
            "rule_version": UNIFIED_RULE_VERSION,
            "publication_policy_version": DEFAULT_PUBLICATION_POLICY_VERSION,
            "publication_states": [_dict_row(row) for row in counts],
            "current_head": current,
            "current_job_count": int(jobs["count"] or 0) if jobs else 0,
            "publication_history": publication_history,
            "publications": publication_history,
            "audit_events": audit_events,
            "automatic_promotion": False,
        }

    def resolve_admin_job_apply_url(self, canonical_job_id: str, *, actor_user_id: str = "") -> dict[str, Any]:
        """Resolve only an employer/official-ATS candidate already in raw data."""

        inspection = self.get_admin_job_inspection(canonical_job_id, include_history=True)
        if inspection is None:
            raise KeyError(f"Canonical job '{canonical_job_id}' not found.")
        candidates = inspection.get("apply_url", {}).get("candidate_urls") or []
        candidate = next(
            (item for item in candidates if item.get("classification") in {"external_employer", "external_ats"}),
            None,
        )
        now = utc_now_iso()
        admin = inspection.get("admin") or {}
        import_ids = [str(item.get("import_id") or "") for item in (inspection.get("raw", {}).get("imports") or []) if item.get("import_id")]
        import_id = import_ids[0] if import_ids else ""
        with self._connect() as connection:
            if candidate is not None:
                current = connection.execute(
                    "SELECT * FROM job_posting_versions WHERE version_id=?",
                    (str(inspection["job"].get("current_version_id") or ""),),
                ).fetchone()
                if current is None:
                    raise ValueError("The canonical job has no current posting version to update.")
                payload = _decode(current["payload_json"], {})
                payload = dict(payload) if isinstance(payload, Mapping) else {}
                selected_url = str(candidate.get("url") or "")
                payload.update(
                    {
                        "apply_url": selected_url,
                        "apply_link": selected_url,
                        "user_facing_apply_url": selected_url,
                        "apply_url_resolution_status": "verified_official_ats" if candidate.get("classification") == "external_ats" else "verified_external_employer",
                        "apply_url_resolution": {
                            "resolved_url": selected_url,
                            "classification": candidate.get("classification"),
                            "resolved_at": now,
                            "source": candidate.get("source"),
                        },
                    }
                )
                self._ensure_version(
                    connection,
                    str(canonical_job_id),
                    title=str(current["title"] or inspection["job"].get("title") or ""),
                    description=str(current["description"] or inspection["job"].get("description") or ""),
                    location=str(current["location"] or inspection["job"].get("location_raw") or ""),
                    apply_url=selected_url,
                    content_hash=self._payload_hash(payload),
                    source_observation_id=str(current["source_observation_id"] or admin.get("source_observation_ids", [""])[0]),
                    payload=payload,
                    now=now,
                )
                result = {
                    "action": "resolve_apply_url",
                    "status": "resolved",
                    "resolved_url": selected_url,
                    "classification": candidate.get("classification"),
                    "evidence": candidate.get("evidence") or [],
                }
            else:
                result = {
                    "action": "resolve_apply_url",
                    "status": "failed",
                    "reason": "No employer or official ATS application candidate was found. Listing and portal URLs were not accepted.",
                }
            connection.execute(
                """
                INSERT INTO admin_job_audit_events (
                    event_id, import_id, actor_user_id, event_type, payload_json, created_at
                ) VALUES (?, ?, ?, 'apply_url_resolution', ?, ?)
                """,
                (f"admin_audit_{uuid4().hex}", import_id, str(actor_user_id or ""), _json(result), now),
            )
        return self.get_admin_job_inspection(str(canonical_job_id), include_history=True) or inspection

    def record_job_review_decision(
        self,
        *,
        import_id: str,
        canonical_job_id: str,
        decision: str,
        actor_user_id: str,
        reason_code: str = "",
    ) -> dict[str, Any]:
        normalized_decision = str(decision or "").strip().casefold()
        if normalized_decision in {"approve", "approved"}:
            normalized_decision = "approved"
        elif normalized_decision in {"reject", "rejected", "not_accepted"}:
            normalized_decision = "not_accepted"
        else:
            raise ValueError("Decision must be approve or reject.")
        now = utc_now_iso()
        import_payload = self.get_job_import(import_id)
        if not import_payload:
            raise KeyError(f"Import '{import_id}' not found.")
        with self._connect() as connection:
            exists = connection.execute(
                """
                SELECT 1 FROM job_source_observations
                WHERE cycle_id=? AND canonical_job_id=? LIMIT 1
                """,
                (str(import_payload.get("cycle_id") or ""), str(canonical_job_id)),
            ).fetchone()
            if exists is None:
                raise KeyError(f"Job '{canonical_job_id}' is not part of import '{import_id}'.")
            connection.execute(
                """
                INSERT INTO admin_job_review_decisions (
                    decision_id, import_id, canonical_job_id, decision, reason_code,
                    actor_user_id, created_at, undone_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, '')
                ON CONFLICT(import_id, canonical_job_id) DO UPDATE SET
                    decision=excluded.decision, reason_code=excluded.reason_code,
                    actor_user_id=excluded.actor_user_id, created_at=excluded.created_at, undone_at=''
                """,
                (
                    f"admin_decision_{uuid4().hex}",
                    str(import_id),
                    str(canonical_job_id),
                    normalized_decision,
                    str(reason_code or ""),
                    str(actor_user_id or ""),
                    now,
                ),
            )
            connection.execute(
                """
                INSERT INTO admin_job_audit_events (
                    event_id, import_id, actor_user_id, event_type, payload_json, created_at
                ) VALUES (?, ?, ?, 'review_decision', ?, ?)
                """,
                (
                    f"admin_audit_{uuid4().hex}",
                    str(import_id),
                    str(actor_user_id or ""),
                    _json({"canonical_job_id": str(canonical_job_id), "decision": normalized_decision, "reason_code": str(reason_code or "")}),
                    now,
                ),
            )
        reviewed = self.list_review_jobs(import_id=import_id, status="all", limit=200, offset=0).get("jobs", [])
        return next(
            (item for item in reviewed if str(item.get("canonical_job_id") or "") == str(canonical_job_id)),
            {},
        )

    def undo_job_review_decision(self, *, import_id: str, canonical_job_id: str, actor_user_id: str) -> None:
        now = utc_now_iso()
        with self._connect() as connection:
            connection.execute(
                "UPDATE admin_job_review_decisions SET decision='', undone_at=?, actor_user_id=?, created_at=? WHERE import_id=? AND canonical_job_id=?",
                (now, str(actor_user_id or ""), now, str(import_id), str(canonical_job_id)),
            )
            connection.execute(
                """
                INSERT INTO admin_job_audit_events (
                    event_id, import_id, actor_user_id, event_type, payload_json, created_at
                ) VALUES (?, ?, ?, 'review_decision_undone', ?, ?)
                """,
                (f"admin_audit_{uuid4().hex}", str(import_id), str(actor_user_id or ""), _json({"canonical_job_id": str(canonical_job_id)}), now),
            )

    @staticmethod
    def _publication_read_model(row: Mapping[str, Any], *, previous_exists: bool = False) -> dict[str, Any]:
        previous_id = str(row.get("previous_publication_id") or "")
        rollback_available = bool(previous_id and previous_exists)
        if rollback_available:
            rollback_reason = ""
        elif not previous_id:
            rollback_reason = "no_previous_publication"
        else:
            rollback_reason = "previous_publication_missing"
        return {
            "publication_id": str(row.get("publication_id") or ""),
            "cycle_id": str(row.get("cycle_id") or ""),
            "status": str(row.get("status") or ""),
            "published_at": str(row.get("published_at") or ""),
            "valid_until": str(row.get("valid_until") or ""),
            "previous_publication_id": previous_id,
            "origin": str(row.get("origin") or "system"),
            "created_by": str(row.get("created_by") or ""),
            "scheduled_run_id": str(row.get("scheduled_run_id") or ""),
            "preflight": _decode(row.get("preflight_json"), {}),
            "policy_version": str(row.get("policy_version") or DEFAULT_PUBLICATION_POLICY_VERSION),
            "rollback_available": rollback_available,
            "rollback_reason": rollback_reason,
        }

    def _build_publication_preflight(
        self,
        connection,
        *,
        previous_publication_id: str,
        next_snapshot: list[Mapping[str, Any]],
        cycle_id: str = "",
        policy_version: str = DEFAULT_PUBLICATION_POLICY_VERSION,
    ) -> dict[str, Any]:
        policy = get_publication_policy(policy_version)
        previous_snapshot: list[Any] = []
        if previous_publication_id:
            previous = connection.execute(
                "SELECT snapshot_json FROM acquisition_publications WHERE publication_id=?",
                (previous_publication_id,),
            ).fetchone()
            if previous is not None:
                decoded = _decode(previous["snapshot_json"], [])
                previous_snapshot = decoded if isinstance(decoded, list) else []
        old = {_snapshot_job_id(item): item for item in previous_snapshot if isinstance(item, Mapping) and _snapshot_job_id(item)}
        new = {_snapshot_job_id(item): item for item in next_snapshot if isinstance(item, Mapping) and _snapshot_job_id(item)}
        additions = sorted(set(new) - set(old))
        removals = sorted(set(old) - set(new))
        changed = sorted(
            job_id for job_id in set(old) & set(new)
            if _snapshot_comparison_key(old[job_id]) != _snapshot_comparison_key(new[job_id])
        )
        closed = sorted(
            job_id for job_id in set(old) & set(new)
            if str(old[job_id].get("lifecycle_state") or "") != "closed"
            and str(new[job_id].get("lifecycle_state") or "") == "closed"
        )
        reopened = sorted(
            job_id for job_id in set(old) & set(new)
            if str(old[job_id].get("lifecycle_state") or "") == "closed"
            and str(new[job_id].get("lifecycle_state") or "") != "closed"
        )
        broken_apply_destinations = sorted(
            job_id for job_id, item in new.items()
            if not str(item.get("apply_url") or "").strip()
            or urlsplit(str(item.get("apply_url") or "")).scheme not in {"http", "https"}
            or not urlsplit(str(item.get("apply_url") or "")).netloc
        )
        completeness_warnings = sorted(
            job_id for job_id, item in new.items()
            if any(not str(item.get(field) or "").strip() for field in ("title", "company", "location"))
        )
        partial_source_warnings: list[dict[str, Any]] = []
        if cycle_id:
            warning_row = connection.execute(
                """
                SELECT json_group_array(json_object(
                    'task_id', COALESCE(task_id,''),
                    'target_id', COALESCE(target_id,''),
                    'status', COALESCE(status,''),
                    'quality_warnings', json(CASE
                        WHEN json_valid(quality_warnings_json) THEN CASE
                            WHEN json_type(quality_warnings_json)='array' THEN quality_warnings_json
                            ELSE '[]' END
                        ELSE '[]' END)
                )) AS warnings_json
                FROM acquisition_tasks WHERE cycle_id=?
                  AND (COALESCE(complete_snapshot,0)=0 OR status IN ('partial','interrupted'))
                """,
                (cycle_id,),
            ).fetchone()
            if warning_row is not None:
                partial_source_warnings = _decode(warning_row["warnings_json"], [])
        warnings: list[dict[str, Any]] = []
        for code, values in (
            ("additions", additions),
            ("removals", removals),
            ("changed_jobs", changed),
            ("closed_jobs", closed),
            ("reopened_jobs", reopened),
            ("broken_apply_destinations", broken_apply_destinations),
            ("completeness", completeness_warnings),
        ):
            if values:
                warnings.append({"code": code, "count": len(values), "items": values})
        if partial_source_warnings:
            warnings.append({"code": "partial_source", "count": len(partial_source_warnings), "items": partial_source_warnings})
        blocking = policy.completeness_mode == "blocking"
        blockers: list[dict[str, Any]] = []
        if blocking:
            if completeness_warnings:
                blockers.append(
                    {"code": "completeness", "count": len(completeness_warnings), "items": completeness_warnings}
                )
            if policy.missing_apply_is_blocker and broken_apply_destinations:
                blockers.append(
                    {
                        "code": "broken_apply_destinations",
                        "count": len(broken_apply_destinations),
                        "items": broken_apply_destinations,
                    }
                )
        blocker_count = sum(int(item["count"]) for item in blockers)
        warning_count = sum(int(item["count"]) for item in warnings)
        return {
            "policy_version": policy.version,
            "completeness_mode": policy.completeness_mode,
            "missing_apply_is_blocker": policy.missing_apply_is_blocker,
            "additions": additions,
            "removals": removals,
            "changed_jobs": changed,
            "closed_jobs": closed,
            "reopened_jobs": reopened,
            "broken_apply_destinations": broken_apply_destinations,
            "partial_source_warnings": partial_source_warnings,
            "completeness_warnings": completeness_warnings,
            "blockers": blockers,
            "warnings": warnings,
            "blocker_count": blocker_count,
            "warning_count": warning_count,
            "report_only": not blocking,
        }

    @staticmethod
    def _record_publication_audit(
        connection,
        *,
        publication_id: str,
        event_type: str,
        actor_user_id: str,
        previous_publication_id: str = "",
        target_publication_id: str = "",
        expected_head_publication_id: str = "",
        payload: Mapping[str, Any] | None = None,
        created_at: str,
    ) -> None:
        connection.execute(
            """
            INSERT INTO publication_audit_events (
                event_id, publication_id, event_type, actor_user_id,
                target_publication_id, previous_publication_id,
                expected_head_publication_id, payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"publication_audit_{uuid4().hex}", publication_id, event_type,
                str(actor_user_id or ""), str(target_publication_id or ""),
                str(previous_publication_id or ""), str(expected_head_publication_id or ""),
                _json(dict(payload or {})), created_at,
            ),
        )

    def list_publication_audit_events(self, *, publication_id: str = "", limit: int = 100) -> list[dict[str, Any]]:
        params: list[Any] = []
        sql = "SELECT * FROM publication_audit_events"
        if str(publication_id or "").strip():
            sql += " WHERE publication_id=?"
            params.append(str(publication_id))
        sql += " ORDER BY created_at DESC, event_id DESC LIMIT ?"
        params.append(max(1, min(500, int(limit))))
        with self._connect() as connection:
            rows = connection.execute(sql, tuple(params)).fetchall()
        result = []
        for row in rows:
            item = _dict_row(row)
            item["payload"] = _decode(item.pop("payload_json", "{}"), {})
            result.append(item)
        return result

    def restore_publication(self, confirmation: RestorePublicationConfirmation) -> str:
        if not isinstance(confirmation, RestorePublicationConfirmation):
            raise TypeError("restore_publication requires RestorePublicationConfirmation.")
        if not str(confirmation.target_publication_id or "").strip():
            raise ValueError("target_publication_id is required.")
        if not str(confirmation.actor_user_id or "").strip():
            raise PermissionError("Publication restore requires an authorized administrator identity.")
        if confirmation.confirmation != "restore_publication":
            raise ValueError("Typed restore confirmation must be 'restore_publication'.")
        now = utc_now_iso()

        def restore(connection):
            current = connection.execute(
                "SELECT publication_id FROM acquisition_publication_head WHERE head_id=1"
            ).fetchone()
            current_id = str(current["publication_id"] or "") if current is not None else ""
            if current_id != confirmation.expected_head_publication_id:
                raise StalePublicationHeadError(
                    f"Publication head changed; expected '{confirmation.expected_head_publication_id}', found '{current_id}'."
                )
            target = connection.execute(
                "SELECT * FROM acquisition_publications WHERE publication_id=?",
                (confirmation.target_publication_id,),
            ).fetchone()
            if target is None:
                raise KeyError(f"Publication '{confirmation.target_publication_id}' not found.")
            snapshot = _decode(target["snapshot_json"], [])
            if not isinstance(snapshot, list):
                raise ValueError("Target publication snapshot is invalid.")
            publication_id = f"acq_restored_{uuid4().hex}"
            policy = get_publication_policy(str(target["policy_version"] or DEFAULT_PUBLICATION_POLICY_VERSION))
            preflight = self._build_publication_preflight(
                connection,
                previous_publication_id=current_id,
                next_snapshot=snapshot,
                cycle_id="",
                policy_version=policy.version,
            )
            connection.execute(
                """
                INSERT INTO acquisition_publications (
                    publication_id, cycle_id, status, snapshot_json, published_at, valid_until,
                    previous_publication_id, origin, created_by, scheduled_run_id,
                    preflight_json, policy_version
                ) VALUES (?, ?, 'valid', ?, ?, ?, ?, 'restored', ?, '', ?, ?)
                """,
                (
                    publication_id, f"restore_{uuid4().hex}", _json(snapshot), now,
                    str(target["valid_until"] or ""), current_id, confirmation.actor_user_id,
                    _json(preflight), policy.version,
                ),
            )
            _insert_publication_jobs_batched(
                connection,
                publication_id=publication_id,
                canonical_job_ids=(
                    _snapshot_job_id(item) for item in snapshot if _snapshot_job_id(item)
                ),
            )
            if current_id:
                changed = connection.execute(
                    """
                    UPDATE acquisition_publication_head
                    SET publication_id=?, updated_at=?
                    WHERE head_id=1 AND publication_id=?
                    """,
                    (publication_id, now, current_id),
                ).rowcount
                if changed != 1:
                    raise StalePublicationHeadError("Publication head changed during restore.")
            else:
                inserted = connection.execute(
                    """
                    INSERT INTO acquisition_publication_head (head_id, publication_id, updated_at)
                    VALUES (1, ?, ?)
                    ON CONFLICT(head_id) DO NOTHING
                    """,
                    (publication_id, now),
                ).rowcount
                if inserted != 1:
                    raise StalePublicationHeadError("Publication head changed during restore.")
            self._record_publication_audit(
                connection,
                publication_id=publication_id,
                event_type="publication_restored",
                actor_user_id=confirmation.actor_user_id,
                previous_publication_id=current_id,
                target_publication_id=confirmation.target_publication_id,
                expected_head_publication_id=confirmation.expected_head_publication_id,
                payload={"target_publication_id": confirmation.target_publication_id},
                created_at=now,
            )
            return publication_id

        return self._run_transaction(restore)

    def _publication_snapshot_rows(self, connection, canonical_job_ids: Iterable[str]) -> list[dict[str, Any]]:
        ids = tuple(dict.fromkeys(str(item) for item in canonical_job_ids if str(item).strip()))
        if not ids:
            return []
        placeholders = ",".join("?" for _ in ids)
        rows = connection.execute(
            f"""
            SELECT j.canonical_job_id, c.canonical_name AS company, j.title, j.location,
                   j.canonical_url, COALESCE(v.apply_url, '') AS apply_url,
                   j.lifecycle_state, j.current_version_id, v.description,
                   v.payload_json AS source_payload
            FROM canonical_jobs j
            JOIN canonical_companies c ON c.company_id=j.company_id
            LEFT JOIN job_posting_versions v ON v.version_id=j.current_version_id
            WHERE j.canonical_job_id IN ({placeholders})
            ORDER BY j.title, j.canonical_job_id
            """,
            ids,
        ).fetchall()
        result = []
        for row in rows:
            item = _dict_row(row)
            item["source_payload"] = _decode(item.get("source_payload"), {})
            result.append(item)
        return result

    def create_job_import_preview(self, import_id: str, *, actor_user_id: str = "") -> dict[str, Any]:
        import_payload = self.get_job_import(import_id)
        if not import_payload:
            raise KeyError(f"Import '{import_id}' not found.")
        cycle_id = str(import_payload.get("cycle_id") or "")
        if not cycle_id:
            raise ValueError("Import has not completed yet.")
        now = utc_now_iso()
        with self._connect() as connection:
            current = connection.execute(
                "SELECT publication_id FROM acquisition_publication_head WHERE head_id=1"
            ).fetchone()
            previous_publication_id = str(current["publication_id"] or "") if current is not None else ""
            current_ids = []
            if previous_publication_id:
                current_ids = [
                    str(row["canonical_job_id"])
                    for row in connection.execute(
                        """
                        SELECT pj.canonical_job_id
                        FROM acquisition_publication_jobs pj
                        WHERE pj.publication_id=?
                          AND EXISTS (
                              SELECT 1
                              FROM job_source_observations o
                              LEFT JOIN acquisition_targets t ON t.target_id=o.target_id
                              WHERE o.canonical_job_id=pj.canonical_job_id
                                AND COALESCE(t.quarantined, 0)=0
                                AND COALESCE(t.target_kind, '') <> 'fixture'
                          )
                        """,
                        (previous_publication_id,),
                    ).fetchall()
                ]
            approved_ids = [
                str(row["canonical_job_id"])
                for row in connection.execute(
                    """
                    SELECT d.canonical_job_id
                    FROM admin_job_review_decisions d
                    JOIN job_source_cycle_observations o ON o.canonical_job_id=d.canonical_job_id AND o.cycle_id=?
                    WHERE d.import_id=? AND d.decision='approved'
                    """,
                    (cycle_id, str(import_id)),
                ).fetchall()
            ]
            canonical_ids = tuple(dict.fromkeys([*current_ids, *approved_ids]))
            snapshot = self._publication_snapshot_rows(connection, canonical_ids)
            preflight = self._build_publication_preflight(
                connection,
                previous_publication_id=previous_publication_id,
                next_snapshot=snapshot,
                cycle_id=cycle_id,
                policy_version=DEFAULT_PUBLICATION_POLICY_VERSION,
            )
            existing = connection.execute(
                "SELECT publication_id FROM acquisition_publications WHERE cycle_id=? AND status='staging' LIMIT 1",
                (cycle_id,),
            ).fetchone()
            publication_id = str(existing["publication_id"] or "") if existing is not None else f"acq_review_{uuid4().hex}"
            if existing is None:
                connection.execute(
                    """
                    INSERT INTO acquisition_publications (
                        publication_id, cycle_id, status, snapshot_json, published_at,
                        valid_until, previous_publication_id, origin, created_by,
                        scheduled_run_id, preflight_json, policy_version
                    ) VALUES (?, ?, 'staging', ?, ?, '', ?, 'administrator', ?, '', ?, ?)
                    """,
                    (
                        publication_id, cycle_id, _json(snapshot), now, previous_publication_id,
                        str(actor_user_id or ""), _json(preflight), DEFAULT_PUBLICATION_POLICY_VERSION,
                    ),
                )
            else:
                connection.execute(
                    """
                    UPDATE acquisition_publications
                    SET snapshot_json=?, previous_publication_id=?, origin='administrator',
                        created_by=?, scheduled_run_id='', preflight_json=?, policy_version=?
                    WHERE publication_id=?
                    """,
                    (
                        _json(snapshot), previous_publication_id, str(actor_user_id or ""),
                        _json(preflight), DEFAULT_PUBLICATION_POLICY_VERSION, publication_id,
                    ),
                )
                connection.execute("DELETE FROM acquisition_publication_jobs WHERE publication_id=?", (publication_id,))
            connection.executemany(
                "INSERT INTO acquisition_publication_jobs (publication_id, canonical_job_id) VALUES (?, ?)",
                [(publication_id, item) for item in canonical_ids],
            )
            connection.execute(
                "UPDATE admin_job_imports SET preview_publication_id=?, updated_at=? WHERE import_id=?",
                (publication_id, now, str(import_id)),
            )
            connection.execute(
                """
                INSERT INTO admin_job_audit_events (
                    event_id, import_id, actor_user_id, event_type, payload_json, created_at
                ) VALUES (?, ?, ?, 'publication_preview_created', ?, ?)
                """,
                (
                    f"admin_audit_{uuid4().hex}",
                    str(import_id),
                    str(actor_user_id or ""),
                    _json({"publication_id": publication_id, "jobs": len(snapshot)}),
                    now,
                ),
            )
        return self.get_job_import_preview(publication_id) or {}

    def get_job_import_preview(self, publication_id: str = "") -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT publication_id, cycle_id, status, snapshot_json, published_at, valid_until,
                       previous_publication_id, origin, created_by, scheduled_run_id,
                       preflight_json, policy_version
                FROM acquisition_publications WHERE publication_id=?
                """,
                (str(publication_id or ""),),
            ).fetchone()
        if row is None:
            return None
        snapshot = _decode(row["snapshot_json"], [])
        result = self._publication_read_model(
            _dict_row(row),
            previous_exists=bool(
                row["previous_publication_id"]
                and self._publication_exists(str(row["previous_publication_id"]))
            ),
        )
        result.update({
            "jobs": snapshot if isinstance(snapshot, list) else [],
            "total": len(snapshot) if isinstance(snapshot, list) else 0,
        })
        return result

    def publish_job_import_preview(self, publication_id: str, *, actor_user_id: str = "") -> str:
        preview = self.get_job_import_preview(publication_id)
        if preview is None:
            raise KeyError(f"Publication '{publication_id}' not found.")
        promoted = self.promote_staging_publication(
            publication_id,
            expected_previous_publication_id=str(preview.get("previous_publication_id") or ""),
            origin="administrator",
            created_by=actor_user_id,
            policy_version=str(preview.get("policy_version") or DEFAULT_PUBLICATION_POLICY_VERSION),
        )
        now = utc_now_iso()
        with self._connect() as connection:
            import_row = connection.execute(
                "SELECT import_id FROM admin_job_imports WHERE preview_publication_id=?",
                (str(publication_id),),
            ).fetchone()
            import_id = str(import_row["import_id"] or "") if import_row is not None else ""
            if import_id:
                connection.execute(
                    "UPDATE admin_job_imports SET status='published', publication_id=?, updated_at=? WHERE import_id=?",
                    (str(publication_id), now, import_id),
                )
            connection.execute(
                """
                INSERT INTO admin_job_audit_events (
                    event_id, import_id, actor_user_id, event_type, payload_json, created_at
                ) VALUES (?, ?, ?, 'publication_published', ?, ?)
                """,
                (f"admin_audit_{uuid4().hex}", import_id, str(actor_user_id or ""), _json({"publication_id": str(publication_id)}), now),
            )
        return promoted

    def undo_last_job_publication(self, *, actor_user_id: str = "") -> dict[str, Any]:
        now = utc_now_iso()

        def undo(connection):
            current = connection.execute(
                """
                SELECT p.publication_id, p.previous_publication_id
                FROM acquisition_publications p
                JOIN acquisition_publication_head h ON h.publication_id=p.publication_id AND h.head_id=1
                WHERE p.status='valid' LIMIT 1
                """
            ).fetchone()
            if current is None or not str(current["previous_publication_id"] or ""):
                return {"status": "nothing_to_undo"}
            previous_id = str(current["previous_publication_id"])
            previous = connection.execute(
                "SELECT publication_id, status FROM acquisition_publications WHERE publication_id=?",
                (previous_id,),
            ).fetchone()
            if previous is None:
                return {"status": "needs_attention", "reason": "previous_publication_missing"}
            connection.execute("UPDATE acquisition_publications SET status='undone' WHERE publication_id=?", (str(current["publication_id"]),))
            connection.execute(
                "UPDATE acquisition_publications SET status='valid' WHERE publication_id=?",
                (previous_id,),
            )
            connection.execute(
                "UPDATE acquisition_publication_head SET publication_id=?, updated_at=? WHERE head_id=1",
                (previous_id, now),
            )
            import_row = connection.execute(
                "SELECT import_id FROM admin_job_imports WHERE publication_id=? OR preview_publication_id=? ORDER BY created_at DESC LIMIT 1",
                (str(current["publication_id"]), str(current["publication_id"])),
            ).fetchone()
            import_id = str(import_row["import_id"] or "") if import_row is not None else ""
            connection.execute(
                """
                INSERT INTO admin_job_audit_events (
                    event_id, import_id, actor_user_id, event_type, payload_json, created_at
                ) VALUES (?, ?, ?, 'publication_undone', ?, ?)
                """,
                (f"admin_audit_{uuid4().hex}", import_id, str(actor_user_id or ""), _json({"from": str(current["publication_id"]), "to": previous_id}), now),
            )
            return {"status": "undone", "restored_publication_id": previous_id, "undone_publication_id": str(current["publication_id"])}

        return self._run_transaction(undo)

    def list_job_import_audit_events(self, *, import_id: str = "", limit: int = 100) -> list[dict[str, Any]]:
        predicates = []
        params: list[Any] = []
        if str(import_id or "").strip():
            predicates.append("import_id=?")
            params.append(str(import_id))
        sql = "SELECT * FROM admin_job_audit_events"
        if predicates:
            sql += " WHERE " + " AND ".join(predicates)
        sql += " ORDER BY created_at DESC, event_id DESC LIMIT ?"
        params.append(max(1, min(500, int(limit))))
        with self._connect() as connection:
            rows = connection.execute(sql, tuple(params)).fetchall()
        result = []
        for row in rows:
            item = _dict_row(row)
            item["payload"] = _decode(item.pop("payload_json", "{}"), {})
            result.append(item)
        return result

    @staticmethod
    def _target_payload(row: dict[str, Any]) -> dict[str, Any]:
        row["enabled"] = _bool(row.get("enabled"))
        row["publication_enabled"] = _bool(row.get("publication_enabled"))
        row["quarantined"] = _bool(row.get("quarantined"))
        row["config"] = _decode(row.pop("config_json", "{}"), {})
        return row

    @staticmethod
    def _request_payload(row: dict[str, Any]) -> dict[str, Any]:
        row["credits_estimated"] = int(row.get("credits_estimated") or 0)
        row["credits_actual"] = int(row.get("credits_actual") or 0)
        row["direct_request"] = str(row.get("mode") or "") == "direct"
        row["detail"] = _decode(row.pop("detail_json", "{}"), {})
        return row

    @staticmethod
    def _freshness_status(last_success_at: Any) -> str:
        if not str(last_success_at or "").strip():
            return "stale"
        try:
            observed = datetime.fromisoformat(str(last_success_at).replace("Z", "+00:00"))
            if observed.tzinfo is None:
                observed = observed.replace(tzinfo=timezone.utc)
            age_hours = (datetime.now(timezone.utc) - observed.astimezone(timezone.utc)).total_seconds() / 3600
        except ValueError:
            return "stale"
        if age_hours <= 30:
            return "healthy"
        if age_hours <= 48:
            return "degraded"
        return "stale"

    @staticmethod
    def _ensure_company(
        connection,
        name: str,
        entity_kind: str,
        now: str,
        *,
        provenance_url: str = "",
        aliases: Iterable[str] = (),
        identity_key: str = "",
        identity_type: str = "external",
        identity_evidence: Mapping[str, Any] | None = None,
        preferred_company_id: str = "",
    ) -> str:
        normalized_kind = canonical_entity_kind(entity_kind)
        identity_key = str(identity_key or "").strip()
        preferred_company_id = str(preferred_company_id or "").strip()
        row = None
        if identity_key:
            row = connection.execute(
                """
                SELECT c.company_id
                FROM company_identity_keys k
                JOIN canonical_companies c ON c.company_id=k.company_id
                WHERE k.identity_key=? AND c.entity_kind=?
                """,
                (identity_key, normalized_kind),
            ).fetchone()
        if row is not None:
            if preferred_company_id and str(row["company_id"]) != preferred_company_id:
                raise ValueError(
                    f"canonical company identity conflict for {identity_key}: "
                    f"mapped to {row['company_id']}, requested {preferred_company_id}"
                )
            if provenance_url:
                connection.execute(
                    "UPDATE canonical_companies SET provenance_url=?, updated_at=? "
                    "WHERE company_id=? AND provenance_url=''",
                    (provenance_url, now, str(row["company_id"])),
                )
            company_id = str(row["company_id"])
            for alias in aliases:
                SqliteAcquisitionStore._ensure_company_alias(connection, company_id, alias, source="target", now=now)
            SqliteAcquisitionStore._record_company_identity_evidence(
                connection,
                company_id=company_id,
                observed_name=name,
                identity_key=identity_key,
                evidence_type=identity_type,
                evidence=dict(identity_evidence or {}),
                confidence=1.0,
                link_state="linked",
                review_required=False,
                now=now,
            )
            return company_id
        if preferred_company_id:
            existing_preferred = connection.execute(
                "SELECT company_id, entity_kind FROM canonical_companies WHERE company_id=?",
                (preferred_company_id,),
            ).fetchone()
            if existing_preferred is not None:
                if canonical_entity_kind(str(existing_preferred["entity_kind"] or "")) != normalized_kind:
                    raise ValueError(
                        f"canonical company identity conflict for {preferred_company_id}: "
                        f"expected entity kind {normalized_kind}"
                    )
                company_id = preferred_company_id
                if provenance_url:
                    connection.execute(
                        "UPDATE canonical_companies SET provenance_url=?, updated_at=? "
                        "WHERE company_id=? AND provenance_url=''",
                        (provenance_url, now, company_id),
                    )
                if identity_key:
                    connection.execute(
                        """
                        INSERT OR IGNORE INTO company_identity_keys (
                            identity_key, company_id, identity_type, source, evidence_json, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (identity_key, company_id, str(identity_type or "external"), "acquisition", _json(dict(identity_evidence or {})), now, now),
                    )
                for alias in aliases:
                    SqliteAcquisitionStore._ensure_company_alias(connection, company_id, alias, source="target", now=now)
                SqliteAcquisitionStore._record_company_identity_evidence(
                    connection,
                    company_id=company_id,
                    observed_name=name,
                    identity_key=identity_key,
                    evidence_type=identity_type,
                    evidence=dict(identity_evidence or {}),
                    confidence=1.0,
                    link_state="linked",
                    review_required=False,
                    now=now,
                )
                return company_id
            company_id = preferred_company_id
        else:
            company_id = f"canonical_company_{uuid4().hex}"
        connection.execute(
            """
            INSERT INTO canonical_companies (
                company_id, canonical_name, entity_kind, provenance_url, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (company_id, name, normalized_kind, provenance_url, now, now),
        )
        if identity_key:
            connection.execute(
                """
                INSERT INTO company_identity_keys (
                    identity_key, company_id, identity_type, source, evidence_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (identity_key, company_id, str(identity_type or "external"), "acquisition", _json(dict(identity_evidence or {})), now, now),
            )
        for alias in aliases:
            SqliteAcquisitionStore._ensure_company_alias(connection, company_id, alias, source="target", now=now)
        SqliteAcquisitionStore._record_company_identity_evidence(
            connection,
            company_id=company_id,
            observed_name=name,
            identity_key=identity_key,
            evidence_type=identity_type,
            evidence=dict(identity_evidence or {}),
            confidence=1.0,
            link_state="linked",
            review_required=False,
            now=now,
        )
        return company_id

    @staticmethod
    def _record_company_identity_evidence(
        connection,
        *,
        company_id: str,
        observed_name: str,
        identity_key: str = "",
        target_id: str = "",
        source_observation_id: str = "",
        evidence_type: str = "source_observation",
        evidence_url: str = "",
        evidence: Mapping[str, Any] | None = None,
        confidence: float = 0.0,
        link_state: str = "needs_review",
        review_required: bool = True,
        now: str,
    ) -> None:
        connection.execute(
            """
            INSERT INTO company_identity_evidence (
                evidence_id, company_id, observed_name, normalized_name, identity_key,
                target_id, source_observation_id, evidence_type, evidence_url,
                evidence_json, confidence, link_state, review_required, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"company_identity_evidence_{uuid4().hex}", str(company_id or ""), str(observed_name or ""),
                name_key(observed_name), str(identity_key or ""), str(target_id or ""),
                str(source_observation_id or ""), str(evidence_type or "source_observation"),
                str(evidence_url or ""), _json(dict(evidence or {})), float(confidence or 0),
                str(link_state or "needs_review"), int(bool(review_required)), str(now or utc_now_iso()),
            ),
        )

    @staticmethod
    def _ensure_company_alias(connection, company_id: str, alias: str, *, source: str, now: str) -> None:
        display = str(alias or "").strip()
        alias_key = company_name_key(display)
        if not alias_key:
            return
        owner = connection.execute(
            "SELECT company_id FROM canonical_company_aliases WHERE alias_key=?",
            (alias_key,),
        ).fetchone()
        if owner is not None and str(owner["company_id"]) != str(company_id):
            return
        connection.execute(
            """
            INSERT INTO canonical_company_aliases (
                alias_id, company_id, alias_key, alias_display, source, confidence, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'verified', ?, ?)
            ON CONFLICT(alias_key) DO UPDATE SET
                company_id=excluded.company_id, alias_display=excluded.alias_display,
                source=excluded.source, updated_at=excluded.updated_at
            """,
            (f"company_alias_{uuid4().hex}", str(company_id), alias_key, display, str(source or ""), now, now),
        )

    @staticmethod
    def _record_quality_event(
        connection,
        *,
        cycle_id: str,
        task_id: str,
        target_id: str,
        canonical_job_id: str,
        company_id: str,
        employer_name: str,
        connector: str,
        source_token: str,
        warning_code: str,
        details: Mapping[str, Any] | None = None,
        severity: str = "warning",
    ) -> None:
        connection.execute(
            """
            INSERT INTO acquisition_quality_events (
                event_id, cycle_id, task_id, target_id, canonical_job_id, company_id,
                employer_name, connector, source_token, warning_code, severity, details_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"quality_event_{uuid4().hex}", str(cycle_id or ""), str(task_id or ""), str(target_id or ""),
                str(canonical_job_id or ""), str(company_id or ""), str(employer_name or ""),
                str(connector or ""), str(source_token or ""), str(warning_code or "unknown"),
                str(severity or "warning"), _json(dict(details or {})), utc_now_iso(),
            ),
        )

    @staticmethod
    def _persist_unified_mapping(
        connection,
        *,
        canonical_job_id: str,
        company_id: str,
        source_observation_id: str,
        execution_id: str,
        mapping: Mapping[str, Any],
        job: Mapping[str, Any],
        observed_at: str,
    ) -> None:
        """Persist the typed projection without rewriting source evidence."""

        rule_version = str(mapping.get("rule_version") or UNIFIED_RULE_VERSION)
        now = str(observed_at or utc_now_iso())
        semantic_hash = _normalization_mapping_hash(mapping, job)
        existing_output = connection.execute(
            "SELECT semantic_hash FROM acquisition_rule_outputs WHERE entity_kind='job' AND entity_id=? "
            "AND stage_name='normalization' ORDER BY created_at DESC LIMIT 1", (canonical_job_id,))
        previous = existing_output.fetchone() if existing_output is not None else None
        if previous is not None and str(previous[0]) == semantic_hash:
            return
        fields = mapping.get("fields") if isinstance(mapping.get("fields"), Mapping) else {}
        provenance_sql = """
            INSERT OR IGNORE INTO acquisition_field_provenance (
                provenance_id, entity_kind, entity_id, field_name, source_observation_id,
                raw_value_json, normalized_value_json, state, source, source_field,
                extraction_method, evidence_json, confidence, observed_at, rule_version,
                selected, selection_reason, created_at
            ) VALUES
        """
        def persist_provenance(rows):
            # 18 fields * 50 rows stays under SQLite's legacy 999-parameter
            # limit and avoids the libSQL driver's per-row executemany waits.
            for offset in range(0, len(rows), 50):
                batch = rows[offset:offset + 50]
                connection.execute(
                    provenance_sql + ",".join(["(" + ",".join(["?"] * 18) + ")"] * len(batch)),
                    tuple(value for row in batch for value in row),
                )
        job_provenance_rows = []
        for field_name, record in fields.items():
            if not isinstance(record, Mapping):
                continue
            if not _has_field_evidence(record):
                continue
            selected = int(str(record.get("state") or "unknown") in {"present", "inferred"})
            job_provenance_rows.append(
                (f"field_provenance_{uuid4().hex}", "job", canonical_job_id, str(field_name), source_observation_id,
                 _json(record.get("raw_value")), _json(record.get("normalized_value")), str(record.get("state") or "unknown"),
                 str(record.get("source") or ""), str(record.get("source_field") or ""),
                 str(record.get("extraction_method") or ""), _json(record.get("evidence")),
                 float(record.get("confidence") or 0), str(record.get("observed_at") or now), rule_version,
                 selected, "latest evidence-backed candidate" if selected else "no evidence-backed value", now)
            )
        if job_provenance_rows:
            persist_provenance(job_provenance_rows)
        mapped_company_fields = mapping.get("company_fields") if isinstance(mapping.get("company_fields"), Mapping) else {}
        company_source = job.get("company") if isinstance(job.get("company"), Mapping) else {}
        company_values = {
            "company_identity": job.get("company") if not isinstance(job.get("company"), Mapping) else company_source.get("name") or company_source.get("canonical_name"),
            "website": company_source.get("website") if isinstance(company_source, Mapping) else job.get("website"),
            "careers_url": company_source.get("careers_page") if isinstance(company_source, Mapping) else job.get("careers_page"),
            "industry": company_source.get("industry") if isinstance(company_source, Mapping) else job.get("industry"),
            "company_size": company_source.get("company_size") if isinstance(company_source, Mapping) else job.get("company_size"),
            "headquarters": company_source.get("headquarters") if isinstance(company_source, Mapping) else job.get("headquarters"),
            "logo": company_source.get("logo_url") if isinstance(company_source, Mapping) else job.get("logo_url"),
        }
        company_provenance_rows = []
        for field_name, record in mapped_company_fields.items():
            if not isinstance(record, Mapping):
                continue
            if not _has_field_evidence(record):
                continue
            value = record.get("raw_value")
            company_provenance_rows.append(
                (f"field_provenance_{uuid4().hex}", "company", company_id, str(field_name), source_observation_id,
                 _json(value), _json(record.get("normalized_value")), str(record.get("state") or "unknown"),
                 str(record.get("source") or ""), str(record.get("source_field") or ""),
                 str(record.get("extraction_method") or ""), _json(record.get("evidence")),
                 float(record.get("confidence") or 0), str(record.get("observed_at") or now), rule_version,
                 int(str(record.get("state") or "unknown") in {"present", "inferred"}),
                 "latest evidence-backed candidate" if str(record.get("state") or "unknown") in {"present", "inferred"} else "no evidence-backed value", now)
            )
        for field_name, value in company_values.items():
            known = value not in (None, "", [])
            if not known:
                continue
            company_provenance_rows.append(
                (f"field_provenance_{uuid4().hex}", "company", company_id, field_name, source_observation_id,
                 _json(value), _json(value), "present" if known else "unknown",
                 "source_observation" if known else "", f"company.{field_name}" if known else "",
                 "source_payload" if known else "not_available", _json(value if known else None),
                 0.9 if known else 0, now, rule_version, int(known),
                 "latest evidence-backed candidate" if known else "no evidence-backed value", now)
            )
        if company_provenance_rows:
            persist_provenance(company_provenance_rows)
        output_payload = compact_catalog_payload({
            'unified_mapping': dict(mapping),
            'description_text': job.get('description_text') or job.get('description') or '',
        }).get('unified_mapping', {})
        if job.get('storage_evidence_key'):
            output_payload.update({key: value for key, value in job.items() if key.startswith('storage_evidence_')})
        connection.execute(
            """
            INSERT INTO acquisition_rule_outputs (
                output_id, execution_id, entity_kind, entity_id, source_observation_id,
                stage_name, rule_version, semantic_hash, output_json, created_at
            ) VALUES (?, ?, 'job', ?, ?, 'normalization', ?, ?, ?, ?)
            ON CONFLICT(entity_kind, entity_id, source_observation_id, stage_name, rule_version)
            DO UPDATE SET execution_id=excluded.execution_id, semantic_hash=excluded.semantic_hash,
                output_json=excluded.output_json
            """,
            (
                f"rule_output_{uuid4().hex}", str(execution_id or ""), canonical_job_id, source_observation_id,
                rule_version, semantic_hash,
                _json(output_payload), now,
            ),
        )
        company_urls = mapping.get("company_urls") if isinstance(mapping.get("company_urls"), list) else []
        for item in company_urls:
            if not isinstance(item, Mapping):
                continue
            supplied_lifecycle = item.get("url_lifecycle") or item.get("lifecycle")
            if not supplied_lifecycle:
                supplied_lifecycle = "configured_official" if str(item.get("source") or "") == "configured_official" else "discovered"
            validation_status = str(item.get("validation_status") or "").casefold()
            if validation_status in {"invalid", "blocked"}:
                supplied_lifecycle = "invalid"
            _, canonical_url, structural_reason = structural_url(item.get("url") or item.get("canonical_url"))
            lifecycle = canonical_url_lifecycle(supplied_lifecycle)
            if not canonical_url:
                lifecycle = "invalid"
            SqliteAcquisitionStore._record_company_url_occurrence(
                connection,
                company_id=company_id,
                url_type=canonical_url_type(item.get("url_type") or "other"),
                url=item.get("url") or item.get("canonical_url") or "",
                url_lifecycle=lifecycle,
                source=str(item.get("source") or "source_observation"),
                source_observation_id=source_observation_id,
                evidence={
                    "source_field": str(item.get("source_field") or ""),
                    "rule_version": rule_version,
                    "selected_primary": bool(item.get("selected_primary")),
                    "raw_record": dict(item),
                },
                validation_reason=str(item.get("validation_reason") or structural_reason or ""),
                ignored_reason=str(item.get("ignored_reason") or ""),
                now=now,
                selected_primary=bool(item.get("selected_primary")),
                persist=lifecycle in {"configured_official", "validated"},
            )
        timestamps = mapping.get("timestamps") if isinstance(mapping.get("timestamps"), Mapping) else {}
        timestamp_values = {
            "published_at": timestamps.get("published_at", {}).get("normalized_value") if isinstance(timestamps.get("published_at"), Mapping) else "",
            "source_updated_at": timestamps.get("updated_at", {}).get("normalized_value") if isinstance(timestamps.get("updated_at"), Mapping) else "",
            "closed_at": timestamps.get("closed_at", {}).get("normalized_value") if isinstance(timestamps.get("closed_at"), Mapping) else "",
        }
        connection.execute(
            """
            UPDATE canonical_jobs
            SET published_at=CASE WHEN ? != '' THEN ? ELSE published_at END,
                source_updated_at=CASE WHEN ? != '' THEN ? ELSE source_updated_at END,
                closed_at=CASE WHEN ? != '' THEN ? ELSE closed_at END,
                last_reprocessed_at=?, updated_at=?
            WHERE canonical_job_id=?
            """,
            (
                timestamp_values["published_at"], timestamp_values["published_at"],
                timestamp_values["source_updated_at"], timestamp_values["source_updated_at"],
                timestamp_values["closed_at"], timestamp_values["closed_at"], now, now, canonical_job_id,
            ),
        )
        report_fields: dict[str, Any] = {}
        for field_name, record in fields.items():
            if isinstance(record, Mapping):
                report_fields[field_name] = {
                    "state": str(record.get("state") or "unknown"),
                    "confidence": float(record.get("confidence") or 0),
                    "source": record.get("source"),
                }
        report = {
            "schema_version": "field_matrix_v1", "rule_version": rule_version, "report_only": True,
            "fields": report_fields,
            "rollup": {
                "present": sum(1 for item in report_fields.values() if item["state"] == "present"),
                "total": len(report_fields),
                "warnings": [name for name, item in report_fields.items() if item["state"] != "present"],
            },
        }
        overall_state = "complete" if report["rollup"]["warnings"] == [] else "warning"
        connection.execute(
            """
            INSERT INTO acquisition_completeness_reports (
                report_id, entity_kind, entity_id, rule_version, state, report_json, calculated_at
            ) VALUES (?, 'job', ?, ?, ?, ?, ?)
            ON CONFLICT(entity_kind, entity_id, rule_version) DO UPDATE SET
                state=excluded.state, report_json=excluded.report_json, calculated_at=excluded.calculated_at
            """,
            (f"completeness_{uuid4().hex}", canonical_job_id, rule_version, overall_state, _json(report), now),
        )

    @staticmethod
    def _ensure_company_profile(
        connection,
        company_id: str,
        source: Mapping[str, Any] | None,
        *,
        now: str,
        provenance_url: str = "",
        persist_configured_urls: bool = False,
    ) -> None:
        incoming = _company_profile_payload(source, provenance_url=provenance_url, verified_at=now)
        existing = connection.execute(
            "SELECT profile_json FROM canonical_company_profiles WHERE company_id = ?",
            (str(company_id),),
        ).fetchone()
        current = _decode(existing["profile_json"], {}) if existing is not None else {}
        current_fields = current.get("fields") if isinstance(current, Mapping) else {}
        if not isinstance(current_fields, Mapping):
            current_fields = {}
        merged_fields: dict[str, Any] = {}
        for field in _COMPANY_PROFILE_FIELDS:
            old = current_fields.get(field)
            new = incoming.get("fields", {}).get(field)
            old_known = isinstance(old, Mapping) and str(old.get("state") or "") == "known" and old.get("value") not in (None, "", [])
            new_known = isinstance(new, Mapping) and str(new.get("state") or "") == "known" and new.get("value") not in (None, "", [])
            merged_fields[field] = dict(new if new_known or not old_known else old)
        profile = {"schema_version": "phase_f_v1", "fields": merged_fields}
        profile_status = _profile_status_from_payload(profile)
        logo = merged_fields.get("logo") if isinstance(merged_fields.get("logo"), Mapping) else {}
        logo_source_url = str(logo.get("value") or "") if str(logo.get("state") or "") == "known" else ""
        if existing is None:
            connection.execute(
                """
                INSERT INTO canonical_company_profiles (
                    company_id, profile_json, profile_status, logo_source_url, logo_verified_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (str(company_id), _json(profile), profile_status, logo_source_url, str(logo.get("verified_at") or ""), now, now),
            )
        else:
            connection.execute(
                """
                UPDATE canonical_company_profiles
                SET profile_json=?, profile_status=?, logo_source_url=CASE WHEN ? != '' THEN ? ELSE logo_source_url END,
                    logo_verified_at=CASE WHEN ? != '' THEN ? ELSE logo_verified_at END,
                    updated_at=?
                WHERE company_id=?
                """,
                (
                    _json(profile),
                    profile_status,
                    logo_source_url,
                    logo_source_url,
                    str(logo.get("verified_at") or ""),
                    str(logo.get("verified_at") or ""),
                    now,
                    str(company_id),
                ),
            )
        if persist_configured_urls:
            for field_name, url_type in (("website", "homepage"), ("careers_page", "careers")):
                value = source.get(field_name) if isinstance(source, Mapping) else None
                if value not in (None, "", []):
                    SqliteAcquisitionStore._record_company_url_occurrence(
                        connection,
                        company_id=str(company_id),
                        url_type=url_type,
                        url=value,
                        url_lifecycle="configured_official",
                        source="official_employer_source",
                        evidence={"field": field_name, "provenance_url": provenance_url},
                        now=now,
                        persist=True,
                    )

    @staticmethod
    def _record_company_url_occurrence(
        connection,
        *,
        company_id: str,
        url_type: str,
        url: Any,
        url_lifecycle: str,
        source: str = "",
        source_observation_id: str = "",
        target_id: str = "",
        import_id: str = "",
        checked_in_path: str = "",
        evidence: Mapping[str, Any] | None = None,
        validation_reason: str = "",
        ignored_reason: str = "",
        now: str,
        selected_primary: bool = False,
        persist: bool = False,
    ) -> dict[str, Any]:
        original, canonical_url, structural_reason = structural_url(url)
        lifecycle = canonical_url_lifecycle(url_lifecycle)
        reason = str(validation_reason or structural_reason or "")
        if not canonical_url:
            lifecycle = "invalid"
        normalized_type = canonical_url_type(url_type)
        persisted_company_url_id = ""
        if persist and canonical_url and lifecycle in {"configured_official", "validated"}:
            existing = connection.execute(
                "SELECT * FROM canonical_company_urls WHERE company_id=? AND url_type=? AND canonical_url=?",
                (str(company_id), normalized_type, canonical_url),
            ).fetchone()
            if selected_primary:
                connection.execute(
                    "UPDATE canonical_company_urls SET selected_primary=0, updated_at=? WHERE company_id=? AND url_type=?",
                    (now, str(company_id), normalized_type),
                )
            if existing is None:
                persisted_company_url_id = f"company_url_{uuid4().hex}"
                connection.execute(
                    """
                    INSERT INTO canonical_company_urls (
                        company_url_id, company_id, url_type, url, canonical_url, source,
                        source_observation_id, first_seen_at, last_seen_at, validation_status,
                        redirect_target, selected_primary, rule_version, created_at, updated_at,
                        url_lifecycle, validation_reason, ignored_reason, occurrence_count, source_target_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        persisted_company_url_id, str(company_id), normalized_type, original, canonical_url,
                        str(source or ""), str(source_observation_id or ""), now, now,
                        "valid" if lifecycle == "validated" else "not_validated", "", int(bool(selected_primary)),
                        "company_identity_v1", now, now, lifecycle, reason, str(ignored_reason or ""), 1, str(target_id or ""),
                    ),
                )
            else:
                persisted_company_url_id = str(existing["company_url_id"] or "")
                existing_lifecycle = canonical_url_lifecycle(existing["url_lifecycle"] or "discovered")
                lifecycle_rank = {"discovered": 1, "configured_official": 2, "validated": 3}
                chosen_lifecycle = lifecycle if lifecycle_rank.get(lifecycle, 0) >= lifecycle_rank.get(existing_lifecycle, 0) else existing_lifecycle
                connection.execute(
                    """
                    UPDATE canonical_company_urls
                    SET last_seen_at=?, source=CASE WHEN ? != '' THEN ? ELSE source END,
                        source_observation_id=CASE WHEN ? != '' THEN ? ELSE source_observation_id END,
                        validation_status=CASE WHEN ?='validated' THEN 'valid' ELSE validation_status END,
                        selected_primary=CASE WHEN ?=1 THEN 1 ELSE selected_primary END,
                        url_lifecycle=?, validation_reason=CASE WHEN ? != '' THEN ? ELSE validation_reason END,
                        occurrence_count=occurrence_count+1, updated_at=?
                    WHERE company_url_id=?
                    """,
                    (
                        now, str(source or ""), str(source or ""), str(source_observation_id or ""), str(source_observation_id or ""),
                        lifecycle, int(bool(selected_primary)), chosen_lifecycle, reason, reason, now, persisted_company_url_id,
                    ),
                )
            if existing is not None:
                lifecycle = "duplicate"
        else:
            prior = connection.execute(
                "SELECT 1 FROM canonical_company_url_occurrences WHERE company_id=? AND url_type=? AND canonical_url=? LIMIT 1",
                (str(company_id), normalized_type, canonical_url),
            ).fetchone() if canonical_url else None
            if prior is not None and lifecycle == "discovered":
                lifecycle = "duplicate"

        connection.execute(
            """
            INSERT INTO canonical_company_url_occurrences (
                occurrence_id, company_id, url_type, url, canonical_url, url_lifecycle,
                source, source_observation_id, target_id, import_id, checked_in_path,
                persisted_company_url_id, evidence_json, validation_reason, ignored_reason, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"company_url_occurrence_{uuid4().hex}", str(company_id or ""), normalized_type, original,
                canonical_url, lifecycle, str(source or ""), str(source_observation_id or ""), str(target_id or ""),
                str(import_id or ""), str(checked_in_path or ""), persisted_company_url_id, _json(dict(evidence or {})),
                reason, str(ignored_reason or ""), str(now or utc_now_iso()),
            ),
        )
        return {
            "company_id": str(company_id or ""),
            "url_type": normalized_type,
            "url": original,
            "canonical_url": canonical_url,
            "url_lifecycle": lifecycle,
            "persisted_company_url_id": persisted_company_url_id,
            "validation_reason": reason,
        }

    @staticmethod
    def _find_existing_canonical(
        connection,
        *,
        identity_key: str,
        identity_signature: str,
        original_url: str,
        source_id: str = "",
        application_url: str = "",
        requisition_id: str = "",
    ):
        """Resolve a source URL or an evidence-backed active cross-source match.

        A closed canonical posting is intentionally excluded from the signature
        lookup so a later matching observation creates a new repost record and
        preserves the closed posting's immutable history.

        The signature is only a candidate key.  It is not sufficient evidence
        to merge two source observations: titles and locations are commonly
        reused for distinct openings.  Cross-source signature matching therefore
        requires a shared direct application URL or requisition identifier.
        """

        row = connection.execute(
            "SELECT * FROM canonical_jobs WHERE identity_key = ?",
            (identity_key,),
        ).fetchone()
        if row is not None:
            return row
        evidence_clauses: list[str] = []
        evidence_params: list[str] = []
        normalized_application_url = canonicalize_url(str(application_url or ""))
        if normalized_application_url:
            evidence_clauses.append(
                "EXISTS ("
                "SELECT 1 FROM job_source_observations o "
                "WHERE o.canonical_job_id=canonical_jobs.canonical_job_id "
                "AND COALESCE(NULLIF(o.application_url, ''), NULLIF(o.apply_url, ''))=?"
                ")"
            )
            evidence_params.append(normalized_application_url)
        normalized_requisition_id = " ".join(str(requisition_id or "").casefold().split())
        if normalized_requisition_id:
            evidence_clauses.append(
                "EXISTS ("
                "SELECT 1 FROM job_source_observations o "
                "WHERE o.canonical_job_id=canonical_jobs.canonical_job_id "
                "AND lower(COALESCE(json_extract(o.payload_json, '$.requisition_id'), "
                "json_extract(o.payload_json, '$.requisitionId'), "
                "json_extract(o.payload_json, '$.reference'), ''))=?"
                ")"
            )
            evidence_params.append(normalized_requisition_id)
        if not evidence_clauses:
            return None
        row = connection.execute(
            f"""
            SELECT * FROM canonical_jobs
            WHERE identity_signature=?
              AND lifecycle_state IN ('active', 'stale', 'reposted')
              AND ({' OR '.join(evidence_clauses)})
            ORDER BY
                CASE lifecycle_state
                    WHEN 'active' THEN 0
                    WHEN 'stale' THEN 1
                    ELSE 2
                END,
                first_seen_at,
                canonical_job_id
            LIMIT 1
            """,
            (str(identity_signature or ""), *evidence_params),
        ).fetchone()
        if row is not None:
            return row
        row = connection.execute(
            "SELECT * FROM canonical_jobs WHERE canonical_url = ? ORDER BY first_seen_at, canonical_job_id LIMIT 1",
            (original_url,),
        ).fetchone()
        if row is not None:
            return row
        row = connection.execute(
            """
            SELECT j.*
            FROM canonical_jobs j
            JOIN canonical_job_url_aliases a ON a.canonical_job_id = j.canonical_job_id
            WHERE a.url = ?
            ORDER BY j.updated_at DESC
            LIMIT 1
            """,
            (original_url,),
        ).fetchone()
        return row

    @staticmethod
    def _identity_key(company: str, title: str, location: str, url: str) -> str:
        stable_url = canonicalize_url(url)
        if stable_url:
            return f"url:{stable_url}"
        return f"text:{company.casefold()}|{title.casefold()}|{location.casefold()}"

    @staticmethod
    def _identity_signature(company: str, title: str, location: str) -> str:
        """Stable candidate identity that does not depend on a URL primary key."""

        parts = (company, title, location)
        normalized = "|".join(" ".join(str(part or "").casefold().split()) for part in parts)
        return f"signature:v1:{normalized}"

    @staticmethod
    def _unique_identity_key(connection, base_key: str) -> str:
        candidate = str(base_key or "")
        if not candidate:
            candidate = "text:unknown"
        if connection.execute("SELECT 1 FROM canonical_jobs WHERE identity_key=?", (candidate,)).fetchone() is None:
            return candidate
        return f"{candidate}:repost:{uuid4().hex}"

    @staticmethod
    def _external_canonical(connection, source_id: str, external_job_id: str):
        return connection.execute(
            """
            SELECT j.* FROM canonical_job_external_ids e
            JOIN canonical_jobs j ON j.canonical_job_id = e.canonical_job_id
            WHERE e.source_id=? AND e.external_job_id=?
            LIMIT 1
            """,
            (source_id, external_job_id),
        ).fetchone()

    @staticmethod
    def _upsert_source_state(
        connection,
        *,
        target_id: str,
        canonical_job_id: str,
        external_job_id: str,
        cycle_id: str,
        observed_at: str,
        grace_attempts: int,
    ) -> bool:
        existing = connection.execute(
            """
            SELECT source_state_id, last_seen_at, last_checked_at
            FROM job_source_states
            WHERE target_id=? AND external_job_id=?
            """,
            (target_id, external_job_id),
        ).fetchone()
        if existing is not None and not (
            _observation_is_newer(observed_at, str(existing["last_seen_at"] or ""))
            or _observation_is_newer(observed_at, str(existing["last_checked_at"] or ""))
        ):
            return False
        if existing is None:
            connection.execute(
                """
                INSERT INTO job_source_states (
                    source_state_id, target_id, canonical_job_id, external_job_id,
                    lifecycle_state, absence_count, grace_attempts, last_seen_at,
                    last_checked_at, last_cycle_id, updated_at
                ) VALUES (?, ?, ?, ?, 'active', 0, ?, ?, ?, ?, ?)
                """,
                (
                    f"source_state_{uuid4().hex}",
                    target_id,
                    canonical_job_id,
                    external_job_id,
                    max(1, int(grace_attempts)),
                    observed_at,
                    observed_at,
                    cycle_id,
                    observed_at,
                ),
            )
            return True
        connection.execute(
            """
            UPDATE job_source_states
            SET canonical_job_id=?, lifecycle_state='active', absence_count=0,
                grace_attempts=?, last_seen_at=?, last_checked_at=?,
                last_cycle_id=?, updated_at=?
            WHERE source_state_id=?
            """,
            (
                canonical_job_id,
                max(1, int(grace_attempts)),
                observed_at,
                observed_at,
                cycle_id,
                observed_at,
                str(existing["source_state_id"]),
            ),
        )
        return True

    @staticmethod
    def _recompute_lifecycle(connection, canonical_job_id: str, *, now: str) -> str:
        states = connection.execute(
            "SELECT lifecycle_state FROM job_source_states WHERE canonical_job_id=?",
            (canonical_job_id,),
        ).fetchall()
        values = {str(row["lifecycle_state"] or "unknown") for row in states}
        if "active" in values:
            lifecycle = "active"
        elif "stale" in values:
            lifecycle = "stale"
        elif values and values <= {"closed"}:
            lifecycle = "closed"
        else:
            lifecycle = "unknown"
        connection.execute(
            """
            UPDATE canonical_jobs
            SET lifecycle_state=?,
                updated_at=CASE WHEN updated_at > ? THEN updated_at ELSE ? END
            WHERE canonical_job_id=?
            """,
            (lifecycle, now, now, canonical_job_id),
        )
        return lifecycle

    @staticmethod
    def _payload_hash(job: Mapping[str, Any]) -> str:
        return hashlib.sha256(_json(stable_content_payload(job)).encode("utf-8")).hexdigest()

    @staticmethod
    def _current_content_hash(connection, canonical_job_id: str) -> str:
        row = connection.execute(
            """
            SELECT COALESCE(NULLIF(q.stable_content_hash, ''), v.content_hash) AS stable_hash
            FROM job_posting_versions v
            LEFT JOIN acquisition_version_quality q ON q.version_id=v.version_id
            WHERE v.canonical_job_id = ?
            ORDER BY v.version_number DESC LIMIT 1
            """,
            (canonical_job_id,),
        ).fetchone()
        return str(row["stable_hash"] or "") if row is not None else ""

    @staticmethod
    def _ensure_version(
        connection,
        canonical_job_id: str,
        *,
        title: str,
        description: str,
        location: str,
        apply_url: str,
        content_hash: str,
        source_observation_id: str,
        payload: Mapping[str, Any],
        now: str,
        force_new_version: bool = False,
    ) -> None:
        current = connection.execute(
            """
            SELECT v.version_id, v.content_hash, v.version_number,
                   v.description, v.payload_json,
                   COALESCE(NULLIF(q.stable_content_hash, ''), v.content_hash) AS stable_hash
            FROM job_posting_versions v
            LEFT JOIN acquisition_version_quality q ON q.version_id=v.version_id
            WHERE v.canonical_job_id = ?
            ORDER BY v.version_number DESC LIMIT 1
            """,
            (canonical_job_id,),
        ).fetchone()

        def needs_projection_repair(version_row) -> bool:
            """Detect a missing canonical projection without changing raw history."""

            if str(description or "").strip() and not str(version_row["description"] or "").strip():
                return True
            existing_payload = _decode(version_row["payload_json"], {})
            existing_payload = existing_payload if isinstance(existing_payload, Mapping) else {}
            if existing_payload.get('catalog_storage_version') == 1:
                existing_payload = hydrate_description_aliases(existing_payload, str(version_row['description'] or ''))
            for key in (
                "description_raw",
                "description_html",
                "description_text",
                "normalized_source_metadata",
                "source_timestamps",
                "application_destination",
                "unified_mapping",
                "unified_rule_version",
            ):
                new_value = payload.get(key)
                old_value = existing_payload.get(key)
                if new_value not in (None, "", []) and old_value in (None, "", []):
                    return True
            return False

        if not force_new_version:
            existing_hash = connection.execute(
                """
                SELECT v.version_id, v.description, v.payload_json
                FROM job_posting_versions v
                LEFT JOIN acquisition_version_quality q ON q.version_id=v.version_id
                WHERE v.canonical_job_id=?
                  AND COALESCE(NULLIF(q.stable_content_hash, ''), v.content_hash)=?
                ORDER BY v.version_number DESC, v.created_at DESC
                LIMIT 1
                """,
                (canonical_job_id, content_hash),
            ).fetchone()
            if existing_hash is not None and not needs_projection_repair(existing_hash):
                connection.execute(
                    "UPDATE canonical_jobs SET current_version_id = ? WHERE canonical_job_id = ?",
                    (str(existing_hash["version_id"]), canonical_job_id),
                )
                return
        if (
            not force_new_version
            and current is not None
            and str(current["stable_hash"] or "") == content_hash
            and not needs_projection_repair(current)
        ):
            connection.execute(
                "UPDATE canonical_jobs SET current_version_id = ? WHERE canonical_job_id = ?",
                (str(current["version_id"]), canonical_job_id),
            )
            return
        version_id = f"posting_version_{uuid4().hex}"
        version_number = int(current["version_number"] or 0) + 1 if current is not None else 1
        if payload.get('catalog_storage_version') == 1 and payload.get('storage_evidence_key'):
            durable_payload = compact_catalog_payload(payload)
        else:
            durable_payload, _ = _catalog_storage_payloads(payload)
        connection.execute(
            """
            INSERT INTO job_posting_versions (
                version_id, canonical_job_id, version_number, content_hash, title,
                description, location, apply_url, source_observation_id, payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                version_id,
                canonical_job_id,
                version_number,
                content_hash,
                title,
                description,
                location,
                apply_url,
                source_observation_id,
                _json(durable_payload),
                now,
            ),
        )
        connection.execute(
            """
            INSERT OR REPLACE INTO acquisition_version_quality (
                version_id, canonical_job_id, stable_content_hash, redundant, report_json, calculated_at
            ) VALUES (?, ?, ?, 0, ?, ?)
            """,
            (
                version_id,
                canonical_job_id,
                content_hash,
                _json({
                    "warnings": list(payload.get("quality_warnings") or []),
                    "application": payload.get("application_destination") or {},
                    "normalized_metadata": payload.get("normalized_source_metadata") or {},
                    "completeness": payload.get("quality_completeness") or {},
                }),
                now,
            ),
        )
        connection.execute(
            "UPDATE canonical_jobs SET current_version_id = ? WHERE canonical_job_id = ?",
            (version_id, canonical_job_id),
        )


__all__ = ["SqliteAcquisitionStore"]
