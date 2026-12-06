from copy import deepcopy
from types import SimpleNamespace

import pytest
from backend.api.routes import documents


def context(monkeypatch, payload, *, ready=True, owned=True):
    original = {"asset_id": "mine", "asset_kind": "workspace_cv", "display_name": "CV.pdf",
                "file": {"object_key": "private/original.pdf"},
                "metadata": {"status": "ready" if ready else "processing", "source_text": "Original source text", "parsed_profile": {"name": "Candidate"}}}
    other = {"asset_id": "other", "display_name": "Untouched"}
    persisted, errors, replies = [], [], []
    user = SimpleNamespace(user_id="owner")
    fresh_user = SimpleNamespace(user_id="owner", metadata={"worker_update": True})
    def find(_user, _id):
        assert _user is fresh_user, "Resume changes must use the current worker-persisted user"
        if not owned:
            raise ValueError("Not owned")
        return deepcopy(original)
    monkeypatch.setattr(documents, "_bind_server_globals", lambda: None)
    for key, value in {
        "_get_candidate_asset_by_id": find, "_candidate_asset_is_ready": lambda asset: ready,
        "_load_candidate_assets": lambda user: [deepcopy(original), deepcopy(other)],
        "_persist_candidate_assets": lambda app, user, assets: persisted.append(assets),
    }.items():
        monkeypatch.setattr(documents, key, value, raising=False)
    handler = SimpleNamespace(_read_json_body=lambda: payload, _require_scope=lambda scope: (user, None), _send_json=lambda body, **kwargs: replies.append(body))
    app = SimpleNamespace(repositories=SimpleNamespace(auth_repository=SimpleNamespace(get_user=lambda user_id: fresh_user)))
    ctx = SimpleNamespace(handler=handler, application=app, segments=["documents", "assets", "mine", "details"], query={}, send_error=lambda *args: errors.append(args))
    return ctx, original, other, persisted, errors, replies


def test_details_preserve_uploaded_bytes_source_and_other_resumes(monkeypatch):
    ctx, original, other, persisted, errors, replies = context(monkeypatch, {"display_name": " Same Baseline ", "target_job_title": " Consultant "})
    assert documents._handle_put(ctx) is True
    updated = persisted[0][0]
    assert updated["display_name"] == "Same Baseline"
    assert updated["metadata"]["target_job_title"] == "Consultant"
    assert updated["metadata"]["source_text"] == original["metadata"]["source_text"]
    assert updated["metadata"]["parsed_profile"] == original["metadata"]["parsed_profile"]
    assert updated["file"] == original["file"]
    assert persisted[0][1] == other
    assert not errors and replies[0]["asset_id"] == "mine"


@pytest.mark.parametrize("payload", [{"display_name": " "}, {"display_name": "x" * 201}, {"display_name": "CV", "target_job_title": []}])
def test_invalid_details_do_not_write(monkeypatch, payload):
    ctx, _, _, persisted, errors, _ = context(monkeypatch, payload)
    documents._handle_put(ctx)
    assert errors[0][0] == 422 and not persisted


@pytest.mark.parametrize("ready,owned,status", [(False, True, 422), (True, False, 404)])
def test_unready_or_unowned_resume_cannot_be_changed(monkeypatch, ready, owned, status):
    ctx, _, _, persisted, errors, _ = context(monkeypatch, {"display_name": "CV"}, ready=ready, owned=owned)
    documents._handle_put(ctx)
    assert errors[0][0] == status and not persisted


def test_editor_uses_worker_persisted_profile_instead_of_auth_snapshot(monkeypatch):
    ctx, original, _, persisted, errors, replies = context(monkeypatch, {})
    ctx.segments[-1] = "editor"
    monkeypatch.setattr(documents, "_editor_source_text", lambda app, asset: asset["metadata"]["source_text"])
    monkeypatch.setattr(documents, "build_cv_editor_payload", lambda asset, **kwargs: {"revision": 0, "profile": asset["metadata"]["parsed_profile"]})
    monkeypatch.setattr(documents, "_editor_document_item", lambda app, user, asset: {"asset_id": asset["asset_id"]})
    assert documents._handle_get(ctx) is True
    assert replies[0]["editor"]["profile"] == original["metadata"]["parsed_profile"]
    assert not persisted and not errors


def test_profile_import_uses_current_extraction_and_preserves_asset(monkeypatch):
    ctx, original, _, persisted, errors, _ = context(monkeypatch, {"display_name": "CV", "sync_profile": True})
    from backend.api.server import _merge_profile_metadata
    monkeypatch.setattr(documents, "_merge_profile_metadata", _merge_profile_metadata, raising=False)
    user = ctx.application.repositories.auth_repository.get_user("owner")
    user.display_name = "Existing name"
    user.email = "candidate@example.invalid"
    documents._handle_put(ctx)
    assert user.metadata["profile"]["name"] == "Candidate"
    assert persisted[0][0]["metadata"]["parsed_profile"] == original["metadata"]["parsed_profile"]
    assert not errors
