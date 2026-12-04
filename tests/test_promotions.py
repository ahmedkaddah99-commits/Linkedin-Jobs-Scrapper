from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from backend.application.promotions import (
    CAMPAIGNS_KEY, DEFAULT_CAMPAIGN, get_promotions, get_promotion_preview,
    promotion_checkout_terms, record_promotion_event,
)
from backend.repositories.sqlite_backed import SqliteConfigStore

NOW = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
ID = DEFAULT_CAMPAIGN["campaign_id"]


def test_preview_is_read_only_and_does_not_grant_paid_account_checkout(application):
    preview = get_promotion_preview(application, now=NOW)
    assert preview["preview"] and preview["campaign"]["campaign_id"] == ID
    assert application.repositories.config_store.list_values(prefix="sales.delivery.") == {}
    application.emit_event.assert_not_called()
    with pytest.raises(ValueError):
        promotion_checkout_terms(application, user_id="paid", plan_id="runr_pro",
                                 payload={"campaign_id": ID}, now=NOW)
    assert get_promotion_preview(application, now=NOW + timedelta(days=10))["campaign"] is None


@pytest.fixture
def application(tmp_path):
    return SimpleNamespace(repositories=SimpleNamespace(config_store=SqliteConfigStore(tmp_path / "app.sqlite")), emit_event=Mock())


def get(app, user="alice", plan="free", now=NOW):
    return get_promotions(app, user_id=user, plan_id=plan, now=now)


def event(app, name, user="alice", trigger="", now=NOW):
    return record_promotion_event(app, user_id=user, plan_id="free", campaign_id=ID, event=name, trigger=trigger, now=now)


def test_active_public_campaign_excludes_provider_configuration(application):
    result = get(application)
    assert result["show_banner"] and result["allow_popup"]
    assert result["campaign"]["discount_percent"] == 60
    assert result["campaign"]["offer_id"] == "three_months"
    application.repositories.config_store.set_value(CAMPAIGNS_KEY, [{**DEFAULT_CAMPAIGN, "creem_product_id": "secret", "title": "<b>Sale</b>"}])
    result = get(application)
    assert result["campaign"]["title"] == "Sale"
    assert "creem_product_id" not in result["campaign"]


def test_expiry_disabled_and_paid_filtering(application):
    assert get(application, plan="runr_pro")["campaign"] is None
    assert get(application, now=datetime(2026, 12, 7, 8, tzinfo=timezone.utc))["campaign"] is None
    application.repositories.config_store.set_value(CAMPAIGNS_KEY, [{**DEFAULT_CAMPAIGN, "enabled": False}])
    assert get(application)["campaign"] is None
    application.repositories.config_store.set_value(CAMPAIGNS_KEY, [{**DEFAULT_CAMPAIGN, "audience": "all"}])
    assert get(application, plan="runr_pro")["campaign"]
    application.repositories.config_store.set_value(CAMPAIGNS_KEY, [])
    assert get(application)["campaign"] is None


def test_state_is_account_scoped_daily_and_preserves_actions(application):
    event(application, "action", trigger="recommend")
    event(application, "action", trigger="tailor")
    dismissed = event(application, "dismiss_banner")
    assert dismissed["show_banner"] is False
    assert dismissed["delivery"]["first_recommend_day"] == "2026-12-04"
    assert set(dismissed["delivery"]["actions"]) == {"recommend", "tailor"}
    assert get(application, user="bob")["show_banner"]
    assert get(application, user="bob")["delivery"]["actions"] == {}
    assert get(application, now=NOW + timedelta(days=1))["show_banner"]
    assert application.emit_event.call_args.kwargs["user_id"] == "alice"


def test_popup_claim_is_atomic_and_cooldown_is_24_hours(application):
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: event(application, "popup_shown"), range(2)))
    assert sorted(result["allow_popup"] for result in results) == [False, True]
    assert sorted(result["accepted"] for result in results) == [False, True]
    assert get(application)["allow_popup"] is False
    event(application, "close_popup")
    assert get(application, now=NOW + timedelta(hours=23, minutes=59))["allow_popup"] is False
    assert get(application, now=NOW + timedelta(hours=24))["allow_popup"] is True
    assert sum(call.args == ("promotion_popup_shown",) for call in application.emit_event.call_args_list) == 1


def test_analytics_failure_does_not_hide_committed_popup_claim(application):
    application.emit_event.side_effect = RuntimeError("Analytics temporarily unavailable")
    claimed = event(application, "popup_shown", trigger="recommend")
    assert claimed["accepted"] and claimed["allow_popup"]
    assert get(application)["delivery"]["last_popup_at"] == NOW.isoformat()
    assert not get(application)["allow_popup"]
    repeated = event(application, "popup_shown", trigger="recommend")
    assert not repeated["accepted"] and not repeated["allow_popup"]


def test_action_and_event_validation_cannot_mutate_campaign_configuration(application):
    for name, trigger in [("change_campaign", ""), ("action", ""), ("action", "purchase_admin"), ("banner_shown", "other")]:
        with pytest.raises(ValueError):
            event(application, name, trigger=trigger)
    assert application.repositories.config_store.get_value(CAMPAIGNS_KEY) is None
    with pytest.raises(PermissionError):
        get(application, user="")


def test_job_detail_action_and_placement_are_validated_and_attributed(application):
    result = record_promotion_event(application, user_id="alice", plan_id="free", campaign_id=ID,
                                    event="action", trigger="job_detail", placement="banner", now=NOW)
    assert result["delivery"]["actions"]["job_detail"] == NOW.isoformat()
    assert application.emit_event.call_args.kwargs["payload"]["placement"] == "banner"
    with pytest.raises(ValueError):
        record_promotion_event(application, user_id="alice", plan_id="free", campaign_id=ID,
                               event="banner_shown", placement="forged", now=NOW)


def test_checkout_terms_are_server_owned_and_reject_ineligible_campaign(application):
    forged = {"campaign_id": ID, "plan_id": "free", "offer_id": "one_week", "promo_code": "FORGED", "source_page": "forged"}
    terms = promotion_checkout_terms(application, user_id="alice", plan_id="free", payload=forged, now=NOW)
    assert terms["plan_id"] == "runr_pro"
    assert terms["offer_id"] == "three_months"
    assert terms["promo_code"] == "THANKSGIVING60"
    assert terms["source_page"] == "promotion:" + ID
    for plan, now in [("runr_pro", NOW), ("free", NOW + timedelta(days=10))]:
        with pytest.raises(ValueError):
            promotion_checkout_terms(application, user_id="alice", plan_id=plan, payload=forged, now=now)
    normal = {"plan_id": "runr_pro", "offer_id": "one_week", "promo_code": "REGULAR"}
    assert promotion_checkout_terms(application, user_id="alice", plan_id="free", payload=normal, now=NOW) == normal


def test_route_uses_authenticated_account_and_ignores_forged_identity(application, monkeypatch):
    from backend.api.routes import admin
    auth = SimpleNamespace(user=SimpleNamespace(user_id="alice"), plan_id="free")
    handler = SimpleNamespace(_auth_context=lambda: auth, _send_json=Mock(),
                              _read_json_body=lambda: {"campaign_id": ID, "event": "dismiss_banner", "user_id": "bob", "enabled": False})
    monkeypatch.setattr(admin, "_bind_server_globals", lambda: None)
    monkeypatch.setattr("backend.application.promotions._now", lambda value=None: NOW)
    admin._handle_post(SimpleNamespace(handler=handler, application=application, segments=["promotions", "events"], query={}))
    assert not get(application)["show_banner"]
    assert get(application, user="bob")["show_banner"]
    assert application.repositories.config_store.get_value(CAMPAIGNS_KEY) is None
