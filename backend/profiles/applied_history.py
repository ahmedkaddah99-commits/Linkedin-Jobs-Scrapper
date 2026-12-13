"""Project authorized, frozen vacancies into the existing tracker."""
from __future__ import annotations

from hashlib import sha256
import json


def load_snapshots(application, user, *, details=False):
    store = getattr(application.repositories, "personalized_jobs_store", None)
    loader = getattr(store, "application_history", None)
    if not callable(loader):
        return {}
    result = {}
    for row in loader(user.user_id, include_description=details):
        job = json.loads(row["details"])
        job["source_status"] = row["lifecycle_state"] or "unknown"
        job["source_closed_at"] = row["closed_at"] or ""
        job["application_date"] = row["applied_at"]
        result[row["kind"], row["application_id"]] = job
    return result


def application_records(application, user, records: list[dict], *, snapshots=None) -> list[dict]:
    if snapshots is None:
        snapshots = load_snapshots(application, user)
    result = [dict(record) for record in records]
    known = {item.get("canonical_job_id"): item for item in result if item.get("source") == "personalized_jobs"}
    for (kind, job_id), job in snapshots.items():
        if kind != "catalog":
            continue
        item = known.get(job_id)
        if item is None:
            identifier = "external_personalized_" + sha256(f"{user.user_id}:{job_id}".encode()).hexdigest()[:24]
            item = {"application_id": identifier, "review_id": identifier, "canonical_job_id": job_id,
                    "tracker_status": "applied", "application_status": "Applied",
                    "placed_in_tracker_at": job["application_date"], "source": "personalized_jobs"}
            result.append(item)
        item.update(job)
        item["job_workspace_url"] = ""
    return result
