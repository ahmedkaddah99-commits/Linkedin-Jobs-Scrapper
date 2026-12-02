"""Explicit, account-owned application answers; never infer these from a CV."""

PERSONAL_FIELDS = (
    "first_name", "middle_name", "last_name", "phone_type", "phone_country_code",
    "address_line", "country", "state", "city", "county", "postal_code",
)
WORK_COUNTRIES = {"United States", "Canada", "United Kingdom", "Australia", "Ireland", "New Zealand"}
YES_NO = {"", "Yes", "No", "Decline to state"}
ANSWER_OPTIONS = {
    **{key: YES_NO for key in ("us_citizen", "us_work_authorized", "requires_sponsorship", "disability", "veteran", "lgbtq", "hispanic_latino")},
    "gender": {"", "Male", "Female", "Non-binary", "Non-Binary", "Decline to state"},
    "race": {"", "American Indian or Alaskan Native", "Asian", "Black or African American", "Hispanic or Latino", "White", "Native Hawaiian or Other Pacific Islander", "Two or More Races", "Decline to state"},
    "pronouns": {"", "He/Him", "She/Her", "They/Them", "Other", "Prefer not to say", "Decline to state"},
}
ORIENTATIONS = {"Asexual", "Bisexual", "Gay", "Heterosexual", "Lesbian", "Pansexual", "Queer", "I prefer to self-describe", "Decline to state"}
BASES = {"", "Citizen", "Permanent resident", "Work visa", "Student visa", "Other", "Not currently authorized"}


def _selected(values, allowed, limit=20):
    if not isinstance(values, list):
        return []
    return list(dict.fromkeys(value for value in values if isinstance(value, str) and value in allowed))[:limit]


def normalize_application_details(details):
    if not isinstance(details, dict):
        return {}
    result = {key: value for key, value in details.items() if key in ANSWER_OPTIONS and isinstance(value, str) and value in ANSWER_OPTIONS[key]}
    if "sexual_orientation" in details:
        value = details["sexual_orientation"]
        result["sexual_orientation"] = _selected([value] if isinstance(value, str) else value, ORIENTATIONS)
    if "work_countries" in details:
        result["work_countries"] = _selected(details["work_countries"], WORK_COUNTRIES, 6)
    if isinstance(details.get("work_authorizations"), dict):
        result["work_authorizations"] = {
            country: {key: value for key, value in auth.items() if key in ("citizen", "authorized", "requires_sponsorship", "basis") and isinstance(value, str) and value in (BASES if key == "basis" else YES_NO)}
            for country, auth in details["work_authorizations"].items()
            if country in WORK_COUNTRIES and isinstance(auth, dict)
        }
        us = result["work_authorizations"].get("United States", {})
        for field, legacy in (("citizen", "us_citizen"), ("authorized", "us_work_authorized"), ("requires_sponsorship", "requires_sponsorship")):
            if field in us:
                result[legacy] = us[field]
    return result


def merge_reference_fields(existing, payload, merged):
    for key in PERSONAL_FIELDS:
        if key in payload or key in existing:
            value = payload.get(key) if key in payload else existing.get(key)
            merged[key] = value.strip()[:1000] if isinstance(value, str) else ""
    if "application_details" in payload or "application_details" in existing:
        merged["application_details"] = normalize_application_details(payload.get("application_details") if "application_details" in payload else existing.get("application_details"))
    return merged
