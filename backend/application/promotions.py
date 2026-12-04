"""Server-owned campaigns and account-scoped delivery, using existing config storage."""
from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from threading import RLock

from backend.config.plans import normalize_plan_id

CAMPAIGNS_KEY = "sales.campaigns.v1"
EVENTS = frozenset({"action", "banner_shown", "popup_shown", "close_popup", "dismiss_banner", "offer_clicked", "details_clicked"})
TRIGGERS = frozenset({"recommend", "tour_exit", "apply", "tailor", "autofill", "recommend_return", "pricing_exit", "job_detail"})
PLACEMENTS = frozenset({"", "banner", "popup", "pricing"})
DEFAULT_CAMPAIGN = {
    "campaign_id": "thanksgiving-2026", "enabled": True, "audience": "free",
    "title": "Thanksgiving Sale", "banner_title": "Thanksgiving Sales",
    "subtitle": "Get 3x more interviews with Sprint", "badge_note": "Time Limited Offer",
    "cta": "Get Special Offer", "discount_percent": 60,
    "ends_at": "2026-12-07T07:59:59.000Z", "plan_id": "runr_pro",
    "offer_id": "three_months", "promo_code": "THANKSGIVING60",
    "popup_delay_ms": 0, "popup_cooldown_hours": 24,
    "benefits": [{"heading": "Quality", "body": "Hidden jobs"},
                 {"heading": "Unlimited", "body": "Tailored Resumes"},
                 {"heading": "Free", "body": "Live Career Coaching"}],
}
_LOCK = RLock()


def _now(value=None):
    return (value or datetime.now(timezone.utc)).astimezone(timezone.utc)


def _date(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def _text(value, maximum=250):
    return re.sub(r"<[^>]*>", "", str(value or "")).strip()[:maximum]


def _integer(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _campaigns(store):
    raw = store.get_value(CAMPAIGNS_KEY, None)
    if raw is None:
        raw = [DEFAULT_CAMPAIGN]
    if isinstance(raw, dict):
        raw = raw.get("campaigns", [])
    return [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []


def _eligible(item, plan_id, now):
    end = _date(item.get("ends_at"))
    start = _date(item.get("starts_at")) if item.get("starts_at") else None
    audience = item.get("audience", "free")
    return (item.get("enabled") is True and end is not None and now < end
            and (not item.get("starts_at") or (start is not None and now >= start))
            and (audience == "all" or audience == normalize_plan_id(plan_id)
                 or (isinstance(audience, list) and normalize_plan_id(plan_id) in audience)))


def _public(item):
    fields = {key: _text(item.get(key)) for key in (
        "campaign_id", "title", "banner_title", "subtitle", "badge_note", "cta", "ends_at", "starts_at")}
    fields.update({"plan_id": "runr_pro", "offer_id": "three_months",
                   "discount_percent": max(0, min(100, _integer(item.get("discount_percent", 0)))),
                   "promo_code": _text(item.get("promo_code"), 256),
                   "popup_delay_ms": max(0, min(60000, _integer(item.get("popup_delay_ms", 0)))),
                   "popup_cooldown_hours": 24,
                   "audience": item.get("audience", "free")})
    benefits = item.get("benefits") if isinstance(item.get("benefits"), list) else []
    rotation = item.get("banner_rotation") if isinstance(item.get("banner_rotation"), list) else []
    fields["benefits"] = [{"heading": _text(row.get("heading"), 80), "body": _text(row.get("body"), 160)}
                          for row in benefits[:8] if isinstance(row, dict)]
    fields["banner_rotation"] = [_text(value, 160) for value in rotation[:8]]
    return fields


def _key(user_id, campaign_id):
    if not str(user_id or "").strip():
        raise PermissionError("An authenticated account is required.")
    digest = hashlib.sha256(str(user_id).encode()).hexdigest()
    return f"sales.delivery.v1:{digest}:{campaign_id}"


def _state(raw):
    state = dict(raw) if isinstance(raw, dict) else {}
    state["actions"] = dict(state.get("actions") or {})
    return state


def _response(campaign, state, now):
    last = _date(state.get("last_popup_at"))
    return {"campaign": _public(campaign) if campaign else None, "delivery": state,
            "show_banner": bool(campaign and state.get("banner_dismissed_day") != now.date().isoformat()),
            "allow_popup": bool(campaign and (last is None or now >= last + timedelta(hours=24))),
            "server_time": now.isoformat()}


def get_promotions(application, *, user_id, plan_id, now=None):
    now = _now(now)
    store = application.repositories.config_store
    campaign = next((item for item in _campaigns(store) if _eligible(item, plan_id, now)), None)
    state = _state(store.get_value(_key(user_id, campaign["campaign_id"]), {})) if campaign else {}
    return _response(campaign, state, now)


def get_promotion_preview(application, *, now=None):
    """Public campaign presentation only; never grants eligibility or delivery."""
    now = _now(now)
    campaign = next((item for item in _campaigns(application.repositories.config_store)
                     if _eligible({**item, "audience": "all"}, "free", now)), None)
    return {"campaign": _public(campaign) if campaign else None,
            "preview": True, "server_time": now.isoformat()}


def _required_campaign(application, campaign_id, plan_id, now):
    campaign = next((item for item in _campaigns(application.repositories.config_store)
                     if item.get("campaign_id") == campaign_id and _eligible(item, plan_id, now)), None)
    if campaign is None:
        raise ValueError("This promotion is unavailable or has ended.")
    return campaign


def record_promotion_event(application, *, user_id, plan_id, campaign_id, event, trigger="", placement="", now=None):
    if event not in EVENTS or (trigger and trigger not in TRIGGERS) or (event == "action" and not trigger) or placement not in PLACEMENTS:
        raise ValueError("Invalid promotion event or trigger.")
    now = _now(now)
    campaign = _required_campaign(application, campaign_id, plan_id, now)
    store = application.repositories.config_store
    key = _key(user_id, campaign_id)

    def transition(raw):
        state = _state(raw)
        allowed = _response(campaign, state, now)["allow_popup"]
        if trigger:
            actions = dict(state["actions"])
            actions[trigger] = now.isoformat()
            state["actions"] = actions
            if trigger in {"recommend", "recommend_return"}:
                state.setdefault("first_recommend_day", now.date().isoformat())
        if event == "popup_shown" and allowed:
            state["last_popup_at"] = now.isoformat()
        if event == "dismiss_banner":
            state["banner_dismissed_day"] = now.date().isoformat()
        state["last_event"] = event
        state["last_event_at"] = now.isoformat()
        return state, allowed

    # Acquire the config row's write lock before reading, so two tabs/workers
    # cannot both claim an automatic popup. No additional schema is needed.
    def transaction(connection):
        connection.execute("INSERT INTO app_config (config_key, updated_at, payload_json) VALUES (?, ?, '{}') ON CONFLICT(config_key) DO NOTHING", (key, now.isoformat()))
        row = connection.execute("SELECT payload_json FROM app_config WHERE config_key = ?", (key,)).fetchone()
        state, allowed = transition(json.loads(row["payload_json"]))
        connection.execute("UPDATE app_config SET payload_json = ?, updated_at = ? WHERE config_key = ?", (json.dumps(state), now.isoformat(), key))
        return state, allowed

    with _LOCK:
        if callable(getattr(store, "_run_transaction", None)):
            state, allowed = store._run_transaction(transaction)
        else:
            state, allowed = transition(store.get_value(key, {}))
            store.set_value(key, state)
    accepted = event != "popup_shown" or allowed
    if accepted:
        try:
            application.emit_event("promotion_" + event, user_id=user_id, route="/promotions/events",
                                   source="api", payload={"campaign_id": campaign_id, "trigger": trigger, "placement": placement})
        except Exception:
            # Delivery is already committed. Analytics must not hide a winning
            # popup claim from the caller or consume its cooldown silently.
            logging.getLogger(__name__).exception("Unable to record promotion analytics")
    response = _response(campaign, state, now)
    response["accepted"] = accepted
    if event == "popup_shown":
        response["allow_popup"] = allowed
    return response


def promotion_checkout_terms(application, *, user_id, plan_id, payload, now=None):
    """Customer fields cannot override the configured campaign's purchase terms."""
    campaign_id = str(payload.get("campaign_id") or "").strip()
    if not campaign_id:
        return dict(payload)
    _key(user_id, campaign_id)
    campaign = _required_campaign(application, campaign_id, plan_id, _now(now))
    code = str(campaign.get("promo_code") or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{3,256}", code):
        raise ValueError("This promotion is not ready for checkout.")
    return {**payload, "plan_id": "runr_pro", "offer_id": "three_months", "promo_code": code,
            "source_page": f"promotion:{campaign_id}"}
