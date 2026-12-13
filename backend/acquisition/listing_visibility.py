"""Preserve authoritative listing flags through evidence compaction and publication."""
from collections.abc import Mapping


def listing_visibility(*payloads):
    states = set()
    for payload in payloads:
        if not isinstance(payload, Mapping):
            continue
        if payload.get("listing_visibility") in ("hidden", "listed", "unverified"):
            states.add(payload["listing_visibility"])
        for key in ("is_listed", "isListed"):
            if key not in payload:
                continue
            value = str(payload[key]).strip().lower()
            states.add({"false": "hidden", "0": "hidden", "true": "listed",
                        "1": "listed"}.get(value, "unverified"))
        raw = payload.get("source_raw_payload")
        if isinstance(raw, Mapping):
            states.add(listing_visibility(raw))
    for state in ("hidden", "unverified", "listed"):
        if state in states:
            return state
    return "unknown"


def publication_visibility_reason(payload):
    state = listing_visibility(payload)
    if state == "hidden":
        return "source_explicitly_hidden"
    ashby = any(str(payload.get(k, "")).lower() == "ashby"
                for k in ("source_provider", "source_platform", "source_ats"))
    if state == "unverified" or (ashby and state != "listed"):
        return "source_listing_visibility_unknown"
    return ""
