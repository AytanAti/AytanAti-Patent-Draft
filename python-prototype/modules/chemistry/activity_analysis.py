from __future__ import annotations

import math
import re
from collections import defaultdict
from typing import Any


PROFILE_FIELDS = ("assay", "target", "endpoint", "unit", "conditions")
REQUIRED_PROFILE_FIELDS = ("assay", "target", "endpoint", "unit")


def normalize_activity_text(value: Any) -> str:
    """Normalize labels for exact comparison without translating or guessing."""
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value).strip().casefold())


def _activity_records(compound_records: list[dict[str, Any]]):
    for compound in compound_records:
        payload = compound.get("record") or compound
        for activity in payload.get("biological_activity", []) or []:
            yield compound, activity


def activity_profile_key(activity: dict[str, Any]) -> tuple[str, ...]:
    """Strict profile: assay, target, endpoint, unit and recorded conditions."""
    return tuple(
        normalize_activity_text(activity.get(field))
        for field in PROFILE_FIELDS
    )


def list_activity_profiles(
    compound_records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return exact comparison profiles with required metadata and counts."""
    profiles: dict[tuple[str, ...], dict[str, Any]] = {}
    for compound, activity in _activity_records(compound_records):
        if any(not normalize_activity_text(activity.get(field))
               for field in REQUIRED_PROFILE_FIELDS):
            continue

        key = activity_profile_key(activity)
        if key not in profiles:
            profiles[key] = {
                "key": key,
                "assay": activity.get("assay"),
                "target": activity.get("target"),
                "endpoint": activity.get("endpoint"),
                "unit": activity.get("unit"),
                "conditions": activity.get("conditions"),
                "measurement_count": 0,
                "compound_count": 0,
                "_compound_ids": set(),
            }
        profiles[key]["measurement_count"] += 1
        profiles[key]["_compound_ids"].add(compound.get("id") or compound.get("compound_id"))

    results = []
    for profile in profiles.values():
        profile["compound_count"] = len(profile.pop("_compound_ids"))
        results.append(profile)
    return sorted(
        results,
        key=lambda item: (
            normalize_activity_text(item["endpoint"]),
            normalize_activity_text(item["target"]),
            normalize_activity_text(item["assay"]),
            normalize_activity_text(item["unit"]),
            normalize_activity_text(item.get("conditions")),
        ),
    )


def list_source_activity_labels(
    compound_records: list[dict[str, Any]],
    selected_profile: tuple[str, ...],
) -> dict[str, list[dict[str, Any]]]:
    """List compact, non-numeric labels in one profile without interpreting them."""
    labels: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for compound, activity in _activity_records(compound_records):
        if activity_profile_key(activity) != selected_profile:
            continue
        raw_value = activity.get("value_raw")
        raw_text = str(raw_value or "").strip()
        if (
            activity.get("value") is None
            and activity.get("qualifier") in (None, "", "=")
            and re.fullmatch(r"[A-Za-zА-Яа-я]{1,3}", raw_text)
        ):
            labels[raw_text].append({
                "compound_record_id": compound.get("id"),
                "compound_id": compound.get("compound_id"),
                "compound_number": compound.get("compound_number"),
                "original_ids": (compound.get("record") or compound).get(
                    "original_ids", []
                ),
                "value_raw": raw_value,
                "unit": activity.get("unit"),
                "assay": activity.get("assay"),
                "target": activity.get("target"),
                "endpoint": activity.get("endpoint"),
                "conditions": activity.get("conditions"),
                "sources": activity.get("sources", []),
            })
    return dict(sorted(labels.items()))


def group_activity_records(
    compound_records: list[dict[str, Any]],
    selected_profile: tuple[str, ...],
    strong_cutoff: float,
    moderate_cutoff: float,
    direction: str,
) -> dict[str, Any]:
    """Classify exact, uncensored measurements within one strict profile.

    No unit conversion is performed. Different assay, target, endpoint, unit or
    recorded conditions are not mixed. Values with comparison qualifiers such
    as <, >, <=, >= or ~ are excluded from threshold classification.
    """
    if len(selected_profile) != len(PROFILE_FIELDS):
        raise ValueError("Некорректный профиль сравнения.")
    if direction not in {"lower_is_better", "higher_is_better"}:
        raise ValueError("Неизвестное направление интерпретации показателя.")
    if not math.isfinite(float(strong_cutoff)) or not math.isfinite(float(moderate_cutoff)):
        raise ValueError("Границы категорий должны быть конечными числами.")

    if direction == "lower_is_better" and not strong_cutoff < moderate_cutoff:
        raise ValueError(
            "Для показателей, где меньшее значение лучше, первая граница "
            "должна быть меньше второй."
        )
    if direction == "higher_is_better" and not strong_cutoff > moderate_cutoff:
        raise ValueError(
            "Для показателей, где большее значение лучше, первая граница "
            "должна быть больше второй."
        )

    groups: dict[str, list[dict[str, Any]]] = {
        "strong_activity": [],
        "moderate_activity": [],
        "weak_activity": [],
    }
    reported_labels = list_source_activity_labels(compound_records, selected_profile)
    excluded: list[dict[str, Any]] = []
    other_profiles = 0

    for compound, activity in _activity_records(compound_records):
        if activity_profile_key(activity) != selected_profile:
            other_profiles += 1
            continue

        qualifier = activity.get("qualifier")
        if qualifier not in (None, "", "="):
            excluded.append({
                "compound_id": compound.get("compound_id"),
                "reason": f"Цензурированное или приблизительное значение ({qualifier}); классификация по порогам не выполняется.",
                "value_raw": activity.get("value_raw"),
            })
            continue

        raw_value = activity.get("value_raw")
        if raw_value is not None:
            raw_text = str(raw_value).strip()
            exact_number = re.fullmatch(
                r"[+-]?\d+(?:[.,]\d+)?(?:[eE][+-]?\d+)?",
                raw_text,
            )
            if not exact_number:
                # Preserve compact source labels (for example A/B/C/D) as
                # source-reported categories. They are never mapped to numeric
                # cutoffs or assigned a biological meaning here.
                if activity.get("value") is None and re.fullmatch(
                    r"[A-Za-zА-Яа-я]{1,3}", raw_text
                ):
                    continue
                excluded.append({
                    "compound_id": compound.get("compound_id"),
                    "reason": (
                        "Исходная строка содержит диапазон, погрешность, единицу "
                        "или дополнительный текст; точное значение не выделяется."
                    ),
                    "value_raw": raw_value,
                })
                continue

        value = activity.get("value")
        if value is None:
            excluded.append({
                "compound_id": compound.get("compound_id"),
                "reason": "Нет корректного числового значения.",
                "value_raw": activity.get("value_raw"),
            })
            continue
        try:
            numeric_value = float(value)
        except (TypeError, ValueError):
            numeric_value = math.nan
        if not math.isfinite(numeric_value):
            excluded.append({
                "compound_id": compound.get("compound_id"),
                "reason": "Значение не является конечным числом.",
                "value_raw": activity.get("value_raw"),
            })
            continue

        if direction == "lower_is_better":
            category = (
                "strong_activity" if numeric_value <= strong_cutoff
                else "moderate_activity" if numeric_value <= moderate_cutoff
                else "weak_activity"
            )
        else:
            category = (
                "strong_activity" if numeric_value >= strong_cutoff
                else "moderate_activity" if numeric_value >= moderate_cutoff
                else "weak_activity"
            )

        groups[category].append({
            "compound_record_id": compound.get("id"),
            "compound_id": compound.get("compound_id"),
            "compound_number": compound.get("compound_number"),
            "original_ids": (compound.get("record") or compound).get("original_ids", []),
            "value": numeric_value,
            "value_raw": activity.get("value_raw"),
            "qualifier": qualifier,
            "unit": activity.get("unit"),
            "assay": activity.get("assay"),
            "target": activity.get("target"),
            "endpoint": activity.get("endpoint"),
            "conditions": activity.get("conditions"),
            "sources": activity.get("sources", []),
        })

    for values in groups.values():
        values.sort(key=lambda item: (
            item["value"],
            item.get("compound_number") or 0,
            item.get("compound_id") or "",
        ))

    return {
        "profile": {
            field: selected_profile[index]
            for index, field in enumerate(PROFILE_FIELDS)
        },
        "direction": direction,
        "strong_cutoff": float(strong_cutoff),
        "moderate_cutoff": float(moderate_cutoff),
        "groups": groups,
        "reported_labels": reported_labels,
        "excluded": excluded,
        "other_profile_measurements": other_profiles,
    }
