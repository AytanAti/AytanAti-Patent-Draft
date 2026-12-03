from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError

from modules.llm.llm_client import create_llm_client
from modules.schemas import (
    BiologicalActivity,
    CharacterizationData,
    SourceReference,
    SynthesisData,
)


def _extract_json(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.S)
        if not match:
            raise ValueError("LLM не вернул валидный JSON")
        data = json.loads(match.group(0))
    if not isinstance(data, dict):
        raise ValueError("JSON должен быть объектом")
    return data


def _normalise_for_evidence(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip().casefold()


def _chunk_segments(
    segments: list[dict[str, Any]],
    max_chars: int = 10000,
) -> list[list[dict[str, str]]]:
    """Build prompt-sized batches without losing segment identity."""
    chunks: list[list[dict[str, str]]] = []
    current: list[dict[str, str]] = []
    current_size = 0

    for segment in segments:
        text = str(segment.get("text") or "").strip()
        if not text:
            continue
        segment_id = str(segment.get("segment_id") or "")
        if not segment_id:
            continue

        pieces = [
            text[index:index + max_chars]
            for index in range(0, len(text), max_chars)
        ]
        for piece_index, piece in enumerate(pieces, start=1):
            chunk_id = (
                segment_id if len(pieces) == 1
                else f"{segment_id}_part{piece_index}"
            )
            item = {"segment_id": chunk_id, "text": piece}
            if current and current_size + len(piece) > max_chars:
                chunks.append(current)
                current = []
                current_size = 0
            current.append(item)
            current_size += len(piece)

    if current:
        chunks.append(current)
    return chunks


def _source_references(
    evidence: Any,
    chunk_lookup: dict[str, dict[str, Any]],
    file_id: str,
    file_name: str,
) -> list[SourceReference] | None:
    if not isinstance(evidence, list) or not evidence:
        return None

    references: list[SourceReference] = []
    seen: set[tuple[str, str]] = set()
    for item in evidence:
        if not isinstance(item, dict):
            return None
        segment_id = str(item.get("segment_id") or "")
        quote = str(item.get("quote") or "").strip()
        segment = chunk_lookup.get(segment_id)
        if segment is None or not quote:
            return None

        if _normalise_for_evidence(quote) not in _normalise_for_evidence(
            str(segment.get("text") or "")
        ):
            return None

        key = (segment_id, _normalise_for_evidence(quote))
        if key in seen:
            continue
        seen.add(key)

        source = dict(segment.get("source") or {})
        references.append(
            SourceReference(
                file_id=file_id,
                file_name=file_name,
                page=source.get("page"),
                sheet=source.get("sheet"),
                row=source.get("row"),
                record_index=source.get("record_index"),
                field_path=source.get("field_path"),
                excerpt=quote[:500],
            )
        )
    return references or None


def _normalise_synthesis(item: dict[str, Any]) -> dict[str, Any]:
    result = dict(item)
    for old, new in {
        "starting_material": "starting_materials",
        "starting_material_list": "starting_materials",
        "reagent": "reagents",
        "solvent": "solvents",
        "temperature_c": "temperature",
        "reaction_time_value": "reaction_time",
        "yield": "yield_percent",
    }.items():
        if old in result and new not in result:
            result[new] = result.pop(old)

    for key in ("starting_materials", "reagents", "solvents"):
        value = result.get(key, [])
        if value is None:
            result[key] = []
        elif isinstance(value, str):
            result[key] = [value]
        elif not isinstance(value, list):
            result[key] = [str(value)]

    value = result.get("yield_percent")
    if isinstance(value, str):
        try:
            result["yield_percent"] = float(value.replace("%", "").strip())
        except ValueError:
            result["yield_percent"] = None
    result.pop("evidence", None)
    return result


def _build_prompt(segments: list[dict[str, str]]) -> str:
    payload = json.dumps(segments, ensure_ascii=False)
    return f"""Извлеки из научного документа только явно подтверждённые экспериментальные факты.
Не делай выводов по общим знаниям. Не восстанавливай отсутствующие значения.
Не объединяй данные разных соединений или разных экспериментов.
Каждый извлечённый объект обязан содержать evidence: список объектов с segment_id и
дословной короткой цитатой quote из соответствующего сегмента. Цитата должна
действительно присутствовать в тексте. Если доказательства нет, не извлекай факт.

Верни только JSON следующей формы:
{{
  "synthesis": [
    {{
      "compound_id": null,
      "compound_reference": null,
      "description": null,
      "starting_materials": [],
      "reagents": [],
      "solvents": [],
      "temperature": null,
      "reaction_time": null,
      "yield_percent": null,
      "evidence": [{{"segment_id": "id из входа", "quote": "дословная цитата"}}]
    }}
  ],
  "characterization": [
    {{
      "compound_id": null,
      "compound_reference": null,
      "method": "например IR, NMR, LC-MS или элементный анализ",
      "result": "только сообщённое в источнике значение/интерпретация",
      "evidence": [{{"segment_id": "id из входа", "quote": "дословная цитата"}}]
    }}
  ],
  "biological_activity": [
    {{
      "compound_id": null,
      "compound_reference": null,
      "assay": null,
      "target": null,
      "endpoint": null,
      "value": null,
      "value_raw": "исходная запись значения, если есть",
      "qualifier": null,
      "unit": null,
      "conditions": null,
      "evidence": [{{"segment_id": "id из входа", "quote": "дословная цитата"}}]
    }}
  ]
}}

Правила:
- Не создавай примеры, предположительные значения, типичные температуры или выходы.
- Сохраняй исходные числовые значения, десятичные знаки, единицы и операторы сравнения.
- Если значение указано как <, >, ≤ или ≥, сохрани оператор в qualifier, а исходную
  запись целиком в value_raw.
- Не считай отсутствие упоминания доказательством отсутствия свойства.
- Возвращай пустые массивы, если соответствующих данных нет.
- Не создавай compound ID, которого нет в источнике. Если соединение явно названо,
  сохрани исходный ID в compound_id или буквальное обозначение в compound_reference.
  Если идентификация неясна, оставь оба поля null.
- Не считай заголовки таблиц результатами эксперимента без строки данных.

Сегменты документа:
{payload}
"""


def extract_document_research(
    segments: list[dict[str, Any]],
    source_file_id: str,
    source_file_name: str,
) -> dict[str, Any]:
    """Extract chemistry facts only when the model supplies verifiable evidence."""
    if not segments or not any(str(item.get("text") or "").strip() for item in segments):
        raise ValueError("В документе нет извлечённого текста для анализа")

    client, provider = create_llm_client()
    if provider == "mock":
        return {
            "provider": provider,
            "status": "mock_no_extraction",
            "message": (
                "Mock-режим не анализирует документы и не создаёт химические факты."
            ),
            "data": {
                "synthesis": [],
                "characterization": [],
                "biological_activity": [],
            },
            "rejected_claims": 0,
        }

    chunks = _chunk_segments(segments)
    source_lookup = {item["segment_id"]: item for item in segments}
    output = {
        "synthesis": [],
        "characterization": [],
        "biological_activity": [],
    }
    rejected = 0

    for chunk in chunks:
        chunk_lookup = {}
        for item in chunk:
            original_id = item["segment_id"].split("_part")[0]
            source_segment = source_lookup.get(original_id, {})
            chunk_lookup[item["segment_id"]] = {
                "text": item["text"],
                "source": source_segment.get("source", {}),
            }
        try:
            raw = _extract_json(client.generate(_build_prompt(chunk)))
        except Exception as exc:
            raise ValueError(f"Не удалось обработать фрагмент документа: {exc}") from exc

        for category in output:
            items = raw.get(category, [])
            if items is None:
                continue
            if not isinstance(items, list):
                rejected += 1
                continue

            for item in items:
                if not isinstance(item, dict):
                    rejected += 1
                    continue
                sources = _source_references(
                    item.get("evidence"),
                    chunk_lookup,
                    source_file_id,
                    source_file_name,
                )
                if not sources:
                    rejected += 1
                    continue

                clean_item = dict(item)
                clean_item.pop("evidence", None)
                clean_item["sources"] = [
                    source.model_dump(exclude_none=True) for source in sources
                ]
                try:
                    if category == "synthesis":
                        model = SynthesisData.model_validate(
                            _normalise_synthesis(clean_item)
                        )
                    elif category == "characterization":
                        model = CharacterizationData.model_validate(clean_item)
                    else:
                        model = BiologicalActivity.model_validate(clean_item)
                    output[category].append(
                        model.model_dump(exclude_none=True, mode="json")
                    )
                except ValidationError:
                    rejected += 1

    extracted_count = sum(len(items) for items in output.values())
    return {
        "provider": provider,
        "status": "extracted" if extracted_count else "no_supported_facts",
        "data": output,
        "rejected_claims": rejected,
        "source_file_id": source_file_id,
        "source_file_name": source_file_name,
    }
