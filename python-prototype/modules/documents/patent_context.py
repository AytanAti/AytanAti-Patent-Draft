from __future__ import annotations

from typing import Any
from urllib.parse import urlparse


TEXT_FIELDS = (
    "invention_title",
    "technical_field",
    "technical_problem",
    "proposed_solution",
    "intended_use",
    "target_jurisdiction",
)


def normalize_patent_context(value: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize project context; only complete, explicitly reviewed patent citations are verified."""
    data = value if isinstance(value, dict) else {}
    normalized = {
        field: str(data.get(field) or "").strip()
        for field in TEXT_FIELDS
    }
    references = []
    for raw in data.get("prior_art_references", []) or []:
        if not isinstance(raw, dict):
            continue
        item = {
            key: str(raw.get(key) or "").strip()
            for key in (
                "publication_number",
                "title",
                "publication_date",
                "source_url",
                "disclosure_summary",
                "relevance",
            )
        }
        parsed = urlparse(item["source_url"])
        has_source_url = parsed.scheme in {"http", "https"} and bool(parsed.netloc)
        required = (
            item["publication_number"],
            item["title"],
            item["publication_date"],
            item["source_url"],
            item["disclosure_summary"],
            item["relevance"],
        )
        explicitly_reviewed = raw.get("review_status") == "verified"
        item["review_status"] = (
            "verified"
            if explicitly_reviewed and has_source_url and all(required)
            else "pending"
        )
        references.append(item)
    normalized["prior_art_references"] = references
    return normalized


def append_prior_art_reference(
    context: dict[str, Any] | None,
    reference: dict[str, Any],
) -> dict[str, Any]:
    """Append a source record while preserving the other project context."""
    normalized = normalize_patent_context(context)
    candidate = dict(reference)
    candidate.setdefault("review_status", "pending")
    normalized["prior_art_references"].append(candidate)
    return normalize_patent_context(normalized)
