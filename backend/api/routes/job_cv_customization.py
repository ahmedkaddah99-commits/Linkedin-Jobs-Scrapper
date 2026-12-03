"""Owned-asset CV assistance for the selected published or external job."""
from __future__ import annotations

from collections import OrderedDict
from hashlib import sha256
import json
import os
from threading import Lock
import time

from backend.api.routes.registry import ApiRouteContext, RouteRegistry
from backend.domain.models import TOKEN_SCOPE_ARTIFACTS_READ, TOKEN_SCOPE_ARTIFACTS_WRITE
from backend.profiles.cv_editor import build_cv_editor_payload
from backend.profiles.job_cv_customization import GenerationUnavailable, analyze, generate, normalize_cv
from backend.profiles.job_preparation import prepare_text

_cache: OrderedDict = OrderedDict()
_lock = Lock()
_active: set[str] = set()


def register_routes(registry: RouteRegistry) -> None:
    for action in ("analyze", "generate", "letter", "letter-export", "answer", "assistant"):
        registry.exact("POST", ("cv-customization", action), _handle, auth_required=True,
                       name=f"cv_customization.{action}")
    for action in ("quality", "quality-ai", "repair", "versions", "save", "export"):
        registry.exact("POST", ("cv-customization", action), _prepare, auth_required=True,
                       name=f"cv_customization.{action}")


def _prepare(context: ApiRouteContext) -> None:
    from backend.api.server import _get_candidate_asset_by_id, _load_candidate_assets
    from backend.api.routes.documents import _editor_source_text
    from backend.config.plans import has_runr_pro_access
    from backend.profiles.cv_preparation import checked_cv, deep_quality_report, export_document, fingerprint, proposed_repair, quality_report, save_version

    action = context.segments[-1]
    user, _ = context.require_scope(TOKEN_SCOPE_ARTIFACTS_WRITE if action == "save" else TOKEN_SCOPE_ARTIFACTS_READ)
    payload = context.read_json_body()
    if not isinstance(payload, dict) or len(json.dumps(payload)) > 180000:
        context.send_error(422, "invalid_cv_request", "The CV request is missing or too large."); return
    try:
        asset = _get_candidate_asset_by_id(user, str(payload.get("asset_id") or ""))
        if asset.get("asset_kind") != "workspace_cv": raise ValueError("Choose an uploaded CV.")
        if (asset.get("metadata") or {}).get("status", "ready") != "ready": raise ValueError("Your CV is not ready yet. Finish extraction in Documents before continuing.")
        editor = build_cv_editor_payload(asset, source_text=_editor_source_text(context.application, asset))
        if payload.get("revision") != editor["revision"]:
            context.send_error(409, "cv_revision_changed", "Your baseline CV changed. Select it again to reload."); return
        if action == "versions":
            versions = []
            for item in _load_candidate_assets(user):
                preparation = (item.get("metadata") or {}).get("cv_preparation") or {}
                if preparation.get("source_asset_id") == asset["asset_id"] and preparation.get("job_id") == str(payload.get("job_id") or ""):
                    versions.append({"asset_id": item["asset_id"], **preparation})
            context.send_json({"versions": sorted(versions, key=lambda v: v["saved_at"], reverse=True)}); return
        cv = checked_cv(payload.get("cv"))
        if action == "quality":
            context.send_json({"quality": quality_report(cv)}); return
        if action in {"repair", "quality-ai"} and not has_runr_pro_access(context.application.get_user_plan_id(user.user_id)):
            context.send_error(403, "runr_pro_required", "AI CV repairs are included in Runr Sprint."); return
        # Bound costly work and serialize saves in the same process as generation.
        with _lock:
            if user.user_id in _active:
                context.send_error(429, "cv_request_in_progress", "Your CV request is already running. Please wait."); return
            _active.add(user.user_id)
        try:
            if action == "repair":
                context.send_json({"suggestion": proposed_repair(cv, str(payload.get("issue_id") or ""), payload.get("evidence", ""), payload.get("issue"))})
            elif action == "quality-ai":
                context.send_json({"quality": deep_quality_report(cv)})
            elif action == "export":
                context.send_json(export_document(cv, payload.get("style") or {}, payload.get("format")))
            elif action == "save":
                job = context.application.get_personalized_job_detail(user.user_id, str(payload.get("job_id") or ""))
                if not job: raise ValueError("This job is no longer available.")
                job = {**job, "id": str(payload["job_id"])}
                # Refresh metadata after waiting for the per-user write gate.
                user = context.application.get_user(user.user_id)
                asset = _get_candidate_asset_by_id(user, str(payload["asset_id"]))
                if build_cv_editor_payload(asset)["revision"] != payload["revision"]:
                    context.send_error(409, "cv_revision_changed", "Your baseline CV changed. Reload before saving."); return
                saved = save_version(context.application, user, asset, cv, job, payload["revision"], payload.get("style") or {}, payload.get("quality_report"))
                preparation = saved["metadata"]["cv_preparation"]
                context.send_json({"asset_id": saved["asset_id"], "saved_at": preparation["saved_at"], "cv_hash": fingerprint(cv),
                                   "download_url": saved["file"]["download_url"]})
        finally:
            with _lock: _active.discard(user.user_id)
    except GenerationUnavailable as exc:
        context.send_error(503, "cv_generation_unavailable", str(exc))
    except (ValueError, TypeError, KeyError) as exc:
        context.send_error(422, "invalid_cv_request", str(exc) if isinstance(exc, ValueError) else "Please reload the CV and try again.")


def _handle(context: ApiRouteContext) -> None:
    from backend.api.server import _get_candidate_asset_by_id
    from backend.api.routes.documents import _editor_source_text
    from backend.config.plans import has_runr_pro_access
    user, _ = context.require_scope(TOKEN_SCOPE_ARTIFACTS_READ)
    payload = context.read_json_body()
    if not isinstance(payload, dict) or len(json.dumps(payload)) > 180000:
        context.send_error(422, "invalid_request", "Choose a CV and a job to continue."); return
    action = context.segments[-1]
    preview_allowed = (user.user_id == os.getenv("CV_CUSTOMIZATION_PREVIEW_USER_ID", "")
                       and str(payload.get("job_id") or "") == os.getenv("CV_CUSTOMIZATION_PREVIEW_JOB_ID", "")
                       and bool(os.getenv("CV_CUSTOMIZATION_PREVIEW_JOB_ID")))
    if action not in {"analyze", "letter-export"} and not preview_allowed and not has_runr_pro_access(context.application.get_user_plan_id(user.user_id)):
        context.send_error(403, "runr_pro_required", "AI application preparation is included in Runr Sprint."); return
    try:
        asset = _get_candidate_asset_by_id(user, str(payload.get("asset_id") or ""))
        if asset.get("asset_kind") != "workspace_cv": raise ValueError("Choose an uploaded CV.")
        if (asset.get("metadata") or {}).get("status", "ready") != "ready": raise ValueError("Your CV is not ready yet. Finish extraction in Documents before continuing.")
        job = context.application.get_personalized_job_detail(user.user_id, str(payload.get("job_id") or ""))
        if not job:
            context.send_error(404, "job_not_found", "This job is no longer available."); return
        editor = build_cv_editor_payload(asset, source_text=_editor_source_text(context.application, asset),
                                         shared_profile=dict((user.metadata or {}).get("profile") or {}))
        if payload.get("revision") != editor["revision"]:
            context.send_error(409, "cv_revision_changed", "Your baseline CV changed. Select it again to reload."); return
        cv = normalize_cv(editor["profile"])
        key = sha256(json.dumps([user.user_id, cv, job.get("title"), job.get("description"), job.get("runr_summary"), job.get("structured_description")], sort_keys=True).encode()).hexdigest()
        with _lock:
            cached = _cache.get(key)
            if cached and time.monotonic() - cached[0] > 1800: cached = None
            if user.user_id in _active:
                context.send_error(429, "cv_request_in_progress", "Your CV request is already running. Please wait."); return
            _active.add(user.user_id)
        try:
            if action == "letter-export":
                from backend.profiles.job_preparation import export_letter
                context.send_json(export_letter(payload.get("text"), payload.get("format"), cv.get("name") or "Candidate"))
                return
            if action in {"letter", "answer", "assistant"}:
                result = prepare_text(cv, job, action, payload.get("question", ""), payload.get("current_text", ""))
                context.send_json({**result, "job_id": str(payload.get("job_id")), "revision": editor["revision"]})
                return
            requirements = cached[1] if cached else analyze(cv, job)
            with _lock:
                _cache[key] = (time.monotonic(), requirements)
                _cache.move_to_end(key)
                while len(_cache) > 100: _cache.popitem(last=False)
            if action == "analyze":
                context.send_json({"requirements": requirements, "revision": editor["revision"]})
            else:
                options = payload.get("options") or {}
                if not isinstance(options, dict): raise ValueError("Invalid enhancement choices.")
                if payload.get("working_cv") is not None:
                    from backend.profiles.cv_preparation import checked_cv
                    cv = checked_cv(payload["working_cv"])
                draft, changes = generate(cv, job, requirements, options)
                outcome = 'updated' if any(c['section'] != 'skills' for c in changes) else 'keywords_only' if changes else 'unchanged'
                notice = {'keywords_only':'Selected keywords added. The AI returned no wording changes.',
                          'unchanged':'The AI returned no further changes. You can edit or download this version.'}.get(outcome, '')
                context.send_json({"draft": draft, "changes": changes, "outcome":outcome, "notice":notice,
                                   "requirements": requirements, "generated_by": "deepseek", "revision": editor["revision"]})
        finally:
            with _lock: _active.discard(user.user_id)
    except GenerationUnavailable as exc:
        context.send_error(503, "cv_generation_unavailable", str(exc))
    except (ValueError, TypeError, KeyError) as exc:
        context.send_error(422, "invalid_cv_request", str(exc) if isinstance(exc, ValueError) else "Please reload the CV and try again.")
