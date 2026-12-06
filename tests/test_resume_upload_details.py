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
    def find(_user, _id):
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
    handler = SimpleNamespace(_read_json_body=lambda: payload, _require_scope=lambda scope: (user, None), _send_json=replies.append)
    ctx = SimpleNamespace(handler=handler, application=object(), segments=["documents", "assets", "mine", "details"], query={}, send_error=lambda *args: errors.append(args))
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
