from __future__ import annotations

import hashlib
import io
from copy import deepcopy
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Mapping

from backend.profiles.cv_profile_extraction import (
    extract_cv_profile_fallback,
    normalize_profile_payload,
)
from backend.storage.keys import build_private_object_key


CV_EDITOR_SCHEMA_VERSION = "cv_editor_v1"
MAX_EDITOR_HISTORY = 12


def _normalize_profile_link(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw or raw.lower().startswith(("javascript:", "data:", "vbscript:")):
        return ""
    if "://" not in raw:
        return f"https://{raw.lstrip('//')}"
    return raw


def _profile_social_links(profile: Mapping[str, Any]) -> list[dict[str, str]]:
    values = (
        ("linkedin", "LinkedIn", profile.get("linkedin_url") or profile.get("linkedin")),
        ("github", "GitHub", profile.get("github_url") or profile.get("github")),
        ("website", "Website", profile.get("website") or profile.get("portfolio_url")),
    )
    return [
        {"kind": kind, "label": label, "url": normalized_url}
        for kind, label, value in values
        if (normalized_url := _normalize_profile_link(value))
    ]


@lru_cache(maxsize=3)
def _social_icon_png(kind: str) -> bytes:
    from PIL import Image, ImageDraw

    size = 48
    image = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    draw = ImageDraw.Draw(image)
    color = (13, 148, 136, 255)
    white = (255, 255, 255, 255)
    if kind == "linkedin":
        draw.rounded_rectangle((2, 2, 46, 46), radius=7, fill=color)
        draw.ellipse((10, 10, 16, 16), fill=white)
        draw.rectangle((10, 19, 16, 38), fill=white)
        draw.rectangle((20, 19, 26, 38), fill=white)
        draw.arc((23, 16, 39, 34), start=270, end=90, fill=white, width=6)
    elif kind == "github":
        draw.ellipse((7, 7, 41, 41), fill=color)
        draw.polygon([(10, 14), (14, 4), (21, 11)], fill=color)
        draw.polygon([(38, 14), (34, 4), (27, 11)], fill=color)
        draw.ellipse((16, 18, 20, 22), fill=white)
        draw.ellipse((28, 18, 32, 22), fill=white)
        draw.arc((16, 20, 32, 34), start=0, end=180, fill=white, width=2)
    else:
        draw.ellipse((5, 5, 43, 43), outline=color, width=4)
        draw.line((5, 24, 43, 24), fill=color, width=3)
        draw.arc((14, 5, 34, 43), start=90, end=270, fill=color, width=3)
        draw.arc((14, 5, 34, 43), start=270, end=90, fill=color, width=3)
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


class CvEditorRevisionConflict(ValueError):
    def __init__(self, current_revision: int):
        self.current_revision = int(current_revision)
        super().__init__(
            f"This CV changed elsewhere. Reload revision {self.current_revision} before saving again."
        )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _text(value: Any, *, limit: int = 1200) -> str:
    return " ".join(str(value or "").split())[:limit].strip()


def _multiline(value: Any, *, limit: int = 24) -> list[str]:
    if isinstance(value, list):
        raw_values = value
    else:
        raw_values = str(value or "").replace("\r", "\n").split("\n")
    values: list[str] = []
    seen: set[str] = set()
    for raw_value in raw_values:
        item = " ".join(str(raw_value or "").split()).strip(" -*•")
        if not item or item.casefold() in seen:
            continue
        values.append(item[:600])
        seen.add(item.casefold())
        if len(values) >= limit:
            break
    return values


def _merge_profile_sources(*sources: Mapping[str, Any] | None) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for source in sources:
        if not isinstance(source, Mapping):
            continue
        for key, value in source.items():
            if value not in (None, "", [], {}) and merged.get(str(key)) in (None, "", [], {}):
                merged[str(key)] = deepcopy(value)
    return _normalize_editor_profile(merged)


def _normalize_editor_profile(raw: Mapping[str, Any]) -> dict[str, Any]:
    normalized = normalize_profile_payload(raw)
    titles = raw.get("section_titles")
    if isinstance(titles, Mapping):
        normalized["section_titles"] = {key: value.strip()[:80] for key, value in titles.items()
            if key in {"summary", "experience", "projects", "skills", "education", "languages", "custom"}
            and isinstance(value, str) and value.strip()}
    for key in ("recent_experience", "projects", "education"):
        values = raw.get(key) or []
        if not isinstance(values, list):
            continue
        for index, entry in enumerate(normalized[key]):
            source = values[index] if index < len(values) and isinstance(values[index], Mapping) else {}
            for field in ("location", "url", "summary"):
                if isinstance(source.get(field), str) and source[field].strip():
                    entry[field] = source[field].strip()[:2000]
    if isinstance(raw.get("text_formats"), Mapping):
        from backend.profiles.job_cv_customization import normalize_cv
        formats = normalize_cv({**normalized, "text_formats": raw["text_formats"]}).get("text_formats")
        if formats:
            normalized["text_formats"] = formats
    return normalized


def _editor_profile_from_asset(
    asset: Mapping[str, Any],
    *,
    source_text: str = "",
    shared_profile: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    metadata = dict(asset.get("metadata") or {})
    persisted_editor = metadata.get("cv_editor")
    if isinstance(persisted_editor, Mapping) and isinstance(persisted_editor.get("profile"), Mapping):
        return _normalize_editor_profile(persisted_editor["profile"])

    parsed_profile = metadata.get("parsed_profile")
    fallback_profile = extract_cv_profile_fallback(source_text) if source_text.strip() else {}
    return _merge_profile_sources(parsed_profile, fallback_profile, shared_profile)


def build_cv_editor_payload(
    asset: Mapping[str, Any],
    *,
    source_text: str = "",
    shared_profile: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    metadata = dict(asset.get("metadata") or {})
    persisted_editor = metadata.get("cv_editor")
    revision = 0
    if isinstance(persisted_editor, Mapping):
        try:
            revision = max(0, int(persisted_editor.get("revision") or 0))
        except (TypeError, ValueError):
            revision = 0
    return {
        "schema_version": CV_EDITOR_SCHEMA_VERSION,
        "revision": revision,
        "section_order": persisted_editor.get("section_order") if isinstance(persisted_editor, Mapping) else None,
        "profile": _editor_profile_from_asset(
            asset,
            source_text=source_text,
            shared_profile=shared_profile,
        ),
    }


def profile_to_cv_text(profile: Mapping[str, Any]) -> str:
    normalized = normalize_profile_payload(profile)
    lines: list[str] = []
    identity = [normalized["name"], normalized["role_title"]]
    lines.extend(item for item in identity if item)
    contacts = [
        normalized["email"],
        normalized["phone"],
        normalized["location"],
        normalized["website"],
        normalized["linkedin_url"],
        normalized["github_url"],
    ]
    if any(contacts):
        lines.append(" | ".join(item for item in contacts if item))

    def add_section(title: str, values: list[str]) -> None:
        cleaned = [str(value).strip() for value in values if str(value).strip()]
        if not cleaned:
            return
        lines.extend(["", title, *cleaned])

    add_section("Summary", [normalized["summary"]])
    add_section("Skills", normalized["competencies"])
    if normalized["recent_experience"]:
        lines.extend(["", "Experience"])
        for entry in normalized["recent_experience"]:
            heading = " | ".join(
                value
                for value in (_text(entry.get("title")), _text(entry.get("company")), _text(entry.get("period")))
                if value
            )
            if heading:
                lines.append(heading)
            lines.extend(f"- {bullet}" for bullet in entry.get("bullets") or [])
    if normalized["education"]:
        lines.extend(["", "Education"])
        for entry in normalized["education"]:
            heading = " | ".join(
                value
                for value in (
                    _text(entry.get("degree_title")),
                    _text(entry.get("institution")),
                    _text(entry.get("period")),
                )
                if value
            )
            if heading:
                lines.append(heading)
            lines.extend(f"- {detail}" for detail in entry.get("details") or [])
    if normalized["projects"]:
        lines.extend(["", "Projects"])
        for entry in normalized["projects"]:
            heading = " | ".join(
                value for value in (_text(entry.get("title")), _text(entry.get("period"))) if value
            )
            if heading:
                lines.append(heading)
            lines.extend(f"- {bullet}" for bullet in entry.get("bullets") or [])
    add_section("Languages", normalized["languages"])
    for section in normalized["custom_sections"]:
        heading = _text(section.get("heading"), limit=120)
        section_lines = _multiline(section.get("lines"), limit=24)
        if heading and section_lines:
            lines.extend(["", heading, *[f"- {line}" for line in section_lines]])
    return "\n".join(lines).strip() + "\n"


def create_cv_docx_bytes(profile: Mapping[str, Any], *, title: str = "", section_order: list[str] | None = None, section_titles: dict[str, str] | None = None) -> bytes:
    section_titles = section_titles or profile.get("section_titles") or {}
    if section_order is not None and (not isinstance(section_order, list) or not section_order
            or any(not isinstance(key, str) or key not in {"summary", "experience", "projects", "skills", "education", "languages", "custom"} for key in section_order)
            or len(set(section_order)) != len(section_order)):
        raise ValueError("Invalid CV section order.")
    try:
        from docx import Document
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.opc.constants import RELATIONSHIP_TYPE as RT
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Inches, Pt, RGBColor
    except Exception as exc:
        raise RuntimeError("python-docx is required to create editable CV files.") from exc

    normalized = normalize_profile_payload(profile)
    document = Document()
    section = document.sections[0]
    section.top_margin = Inches(0.55)
    section.bottom_margin = Inches(0.55)
    section.left_margin = Inches(0.7)
    section.right_margin = Inches(0.7)
    normal = document.styles["Normal"]
    normal.font.name = "Aptos"
    normal.font.size = Pt(9.5)
    normal.font.color.rgb = RGBColor(30, 41, 59)

    name = document.add_paragraph()
    name.alignment = WD_ALIGN_PARAGRAPH.CENTER
    name_run = name.add_run(normalized["name"] or title or "CV")
    name_run.bold = True
    name_run.font.size = Pt(24)
    name_run.font.color.rgb = RGBColor(23, 50, 77)
    if normalized["role_title"]:
        role = document.add_paragraph()
        role.alignment = WD_ALIGN_PARAGRAPH.CENTER
        role_run = role.add_run(normalized["role_title"])
        role_run.font.size = Pt(11)
        role_run.font.color.rgb = RGBColor(13, 148, 136)
    contact_values = [normalized["email"], normalized["phone"], normalized["location"]]
    social_links = _profile_social_links(normalized)

    def add_hyperlink(paragraph, label: str, url: str, kind: str) -> None:
        relationship_id = paragraph.part.relate_to(url, RT.HYPERLINK, is_external=True)
        hyperlink = OxmlElement("w:hyperlink")
        hyperlink.set(qn("r:id"), relationship_id)
        icon_run = paragraph.add_run()
        icon_run.add_picture(io.BytesIO(_social_icon_png(kind)), width=Inches(0.12), height=Inches(0.12))
        icon_element = icon_run._r
        icon_element.getparent().remove(icon_element)
        hyperlink.append(icon_element)
        text_run = OxmlElement("w:r")
        run_properties = OxmlElement("w:rPr")
        color = OxmlElement("w:color")
        color.set(qn("w:val"), "0D9488")
        run_properties.append(color)
        underline = OxmlElement("w:u")
        underline.set(qn("w:val"), "single")
        run_properties.append(underline)
        text_run.append(run_properties)
        text_node = OxmlElement("w:t")
        text_node.text = label
        text_run.append(text_node)
        hyperlink.append(text_run)
        paragraph._p.append(hyperlink)

    if any(contact_values) or social_links:
        contact = document.add_paragraph()
        contact.alignment = WD_ALIGN_PARAGRAPH.CENTER
        visible_values = [value for value in contact_values if value]
        if visible_values:
            contact_run = contact.add_run("  |  ".join(visible_values))
            contact_run.font.size = Pt(8.5)
        for index, link in enumerate(social_links):
            if visible_values or index:
                separator = contact.add_run("  |  ")
                separator.font.size = Pt(8.5)
            add_hyperlink(contact, link["label"], link["url"], link["kind"])

    heading_nodes = {}
    def add_heading(text: str, key: str = "") -> None:
        paragraph = document.add_paragraph()
        heading_nodes[paragraph._p] = key or {"Summary": "summary", "Experience": "experience", "Education": "education", "Projects": "projects", "Skills": "skills", "Languages": "languages"}.get(text, "custom")
        paragraph.paragraph_format.space_before = Pt(8)
        paragraph.paragraph_format.space_after = Pt(2)
        heading_key = heading_nodes[paragraph._p]
        heading = (section_titles or {}).get(heading_key) if heading_key != "custom" else None
        run = paragraph.add_run((heading if isinstance(heading, str) and heading.strip() else text).upper())
        run.bold = True
        run.font.size = Pt(9)
        run.font.color.rgb = RGBColor(13, 148, 136)

    def add_formatted(paragraph, text: str, anchor: str) -> None:
        record = (profile.get("text_formats") or {}).get(anchor) or {}
        ranges = record.get("bold", []) if record.get("text") == text else []
        # Browser selections use UTF-16 offsets; convert only complete character boundaries.
        boundaries, units = {0:0}, 0
        for index, character in enumerate(text):
            units += len(character.encode("utf-16-le", errors="surrogatepass")) // 2
            boundaries[units] = index + 1
        spans = [(boundaries[r[0]], boundaries[r[1]]) for r in ranges if isinstance(r, list) and len(r) == 2
                 and all(type(v) is int for v in r) and r[0] in boundaries and r[1] in boundaries and r[0] < r[1]]
        points = sorted({0, len(text), *(v for pair in spans for v in pair)})
        for start, end in zip(points, points[1:]):
            run = paragraph.add_run(text[start:end])
            run.bold = any(a <= start < b for a,b in spans)

    def add_body(text: str, anchor: str = "") -> None:
        paragraph = document.add_paragraph()
        add_formatted(paragraph, text, anchor)
        paragraph.paragraph_format.space_after = Pt(3)

    def add_entry_details(key: str, index: int) -> None:
        # Editor-only fields must survive normalization into the exported document.
        values = profile.get(key) or []
        raw = values[index] if index < len(values) and isinstance(values[index], Mapping) else {}
        location, url = _text(raw.get("location")), _text(raw.get("url"), limit=2000)
        if _text(raw.get("summary"), limit=2000):
            add_body(_text(raw["summary"], limit=2000))
        if location:
            add_body(location)
        if url:
            from urllib.parse import urlsplit
            normalized_url = _normalize_profile_link(url)
            if urlsplit(normalized_url).scheme.lower() in {"http", "https"}:
                paragraph = document.add_paragraph()
                add_hyperlink(paragraph, url, normalized_url, "website")
            else:
                add_body(url)

    if normalized["summary"]:
        add_heading("Summary")
        add_body(normalized["summary"], "summary")
    if normalized["recent_experience"]:
        add_heading("Experience")
        for index, entry in enumerate(normalized["recent_experience"]):
            paragraph = document.add_paragraph()
            paragraph.paragraph_format.space_before = Pt(3)
            run = paragraph.add_run(_text(entry.get("title")) or "Role")
            run.bold = True
            run.font.color.rgb = RGBColor(23, 50, 77)
            meta = " · ".join(value for value in (_text(entry.get("company")), _text(entry.get("period"))) if value)
            if meta:
                paragraph.add_run(f"  {meta}").italic = True
            add_entry_details("recent_experience", index)
            for bi, bullet in enumerate(entry.get("bullets") or []):
                add_formatted(document.add_paragraph(style="List Bullet"), bullet, f"experience.{index}.bullets.{bi}")
    if normalized["education"]:
        add_heading("Education")
        for index, entry in enumerate(normalized["education"]):
            paragraph = document.add_paragraph()
            run = paragraph.add_run(_text(entry.get("degree_title")) or "Education")
            run.bold = True
            meta = " · ".join(value for value in (_text(entry.get("institution")), _text(entry.get("period"))) if value)
            if meta:
                paragraph.add_run(f"  {meta}").italic = True
            add_entry_details("education", index)
            for bi, detail in enumerate(entry.get("details") or []):
                add_formatted(document.add_paragraph(style="List Bullet"), detail, f"education.{index}.bullets.{bi}")
    if normalized["projects"]:
        add_heading("Projects")
        for index, entry in enumerate(normalized["projects"]):
            paragraph = document.add_paragraph()
            run = paragraph.add_run(_text(entry.get("title")) or "Project")
            run.bold = True
            if _text(entry.get("period")):
                paragraph.add_run(f"  {_text(entry.get('period'))}").italic = True
            add_entry_details("projects", index)
            for bi, bullet in enumerate(entry.get("bullets") or []):
                add_formatted(document.add_paragraph(style="List Bullet"), bullet, f"projects.{index}.bullets.{bi}")
    if normalized["competencies"]:
        add_heading("Skills")
        add_body(" · ".join(normalized["competencies"]))
    if normalized["languages"]:
        add_heading("Languages")
        add_body(" · ".join(normalized["languages"]))
    for ci, custom_section in enumerate(normalized["custom_sections"]):
        section_heading = _text(custom_section.get("heading"), limit=120)
        section_lines = _multiline(custom_section.get("lines"), limit=24)
        if section_heading and section_lines:
            add_heading(section_heading, "custom")
            for bi, line in enumerate(section_lines):
                add_formatted(document.add_paragraph(style="List Bullet"), line, f"custom.{ci}.bullets.{bi}")

    if section_order is not None:
        # Preserve identity/contact first; move complete section blocks together.
        groups, current = {key: [] for key in section_order}, None
        for node in list(document._element.body):
            if node in heading_nodes:
                current = heading_nodes[node]
            if current is not None and node.tag != qn("w:sectPr"):
                document._element.body.remove(node)
                if current in groups: groups[current].append(node)
        for key in section_order:
            for node in groups[key]: document._element.body.insert_element_before(node, "w:sectPr")
    output = io.BytesIO()
    document.core_properties.title = title or normalized["name"] or "CV"
    document.save(output)
    return output.getvalue()


def save_cv_editor_asset(
    asset: Mapping[str, Any],
    *,
    user_id: str,
    payload: Mapping[str, Any],
    object_storage: Any,
    download_url: str,
    now: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    current_metadata = dict(asset.get("metadata") or {})
    current_editor = current_metadata.get("cv_editor")
    current_editor_payload = current_editor if isinstance(current_editor, Mapping) else {}
    current_revision = 0
    if isinstance(current_editor, Mapping):
        try:
            current_revision = max(0, int(current_editor.get("revision") or 0))
        except (TypeError, ValueError):
            current_revision = 0
    try:
        base_revision = int(payload.get("base_revision") or 0)
    except (TypeError, ValueError):
        base_revision = 0
    if base_revision != current_revision:
        raise CvEditorRevisionConflict(current_revision)

    raw_profile = payload.get("profile")
    if not isinstance(raw_profile, Mapping):
        raise ValueError("profile is required.")
    profile = _normalize_editor_profile(raw_profile)
    if not profile["name"]:
        raise ValueError("A CV name is required.")
    revision = current_revision + 1
    saved_at = now or _now()
    source_text = profile_to_cv_text(profile)
    docx_bytes = create_cv_docx_bytes(
        profile,
        title=str(asset.get("display_name") or profile["name"] or "CV"),
        section_order=payload.get("section_order", current_editor_payload.get("section_order")),
    )
    content_hash = hashlib.sha256(docx_bytes).hexdigest()
    display_name = str(asset.get("display_name") or "CV").strip() or "CV"
    stem = display_name.rsplit(".", 1)[0] if "." in display_name else display_name
    edited_filename = f"{stem}-edited-v{revision}.docx"
    asset_id = str(asset.get("asset_id") or "").strip()
    if not asset_id:
        raise ValueError("asset_id is required.")
    object_key = build_private_object_key(
        namespace="users",
        owner_id=user_id,
        category="workspace_cv",
        object_id=f"{asset_id}-editor-v{revision}",
        filename=edited_filename,
    )
    object_storage.put(
        object_key,
        docx_bytes,
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        metadata={"user_id": user_id, "asset_id": asset_id, "source": "cv_editor"},
    )

    previous_file = dict(asset.get("file") or {})
    previous_key = str(previous_file.get("object_key") or "").strip()
    history = current_metadata.get("cv_editor_versions")
    history = list(history) if isinstance(history, list) else []
    if previous_key:
        history.insert(
            0,
            {
                "revision": current_revision,
                "object_key": previous_key,
                "saved_at": str(current_editor_payload.get("updated_at") or current_metadata.get("processed_at") or ""),
            },
        )

    updated_asset = deepcopy(dict(asset))
    updated_asset["display_name"] = edited_filename
    updated_metadata = dict(current_metadata)
    updated_metadata.update(
        {
            "source_text": source_text,
            "source_char_count": len(source_text),
            "content_sha256": content_hash,
            "status": "ready",
            "parsed_profile": profile,
            "cv_editor": {
                "schema_version": CV_EDITOR_SCHEMA_VERSION,
                "revision": revision,
                "updated_at": saved_at,
                "profile": profile,
                "section_order": payload.get("section_order", current_editor_payload.get("section_order")),
            },
            "cv_editor_versions": history[:MAX_EDITOR_HISTORY],
        }
    )
    updated_asset["metadata"] = updated_metadata
    updated_asset["file"] = {
        **previous_file,
        "path": "",
        "object_key": object_key,
        "download_url": download_url,
        "mime_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "extension": "docx",
    }
    return updated_asset, {
        "schema_version": CV_EDITOR_SCHEMA_VERSION,
        "revision": revision,
        "profile": profile,
        "section_order": payload.get("section_order", current_editor_payload.get("section_order")),
        "saved_at": saved_at,
        "download_filename": edited_filename,
    }


__all__ = [
    "CV_EDITOR_SCHEMA_VERSION",
    "CvEditorRevisionConflict",
    "build_cv_editor_payload",
    "create_cv_docx_bytes",
    "profile_to_cv_text",
    "save_cv_editor_asset",
]
