import json
import re

from pydantic import ValidationError

from modules.llm.llm_client import create_llm_client
from modules.schemas import SynthesisData, SourceReference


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


def _normalize(data: dict) -> dict:
    synonyms = {
        "starting_material": "starting_materials",
        "starting_material_list": "starting_materials",
        "reagent": "reagents",
        "solvent": "solvents",
        "temperature_c": "temperature",
        "reaction_time_value": "reaction_time",
        "yield": "yield_percent",
    }
    normalized = dict(data)
    for old, new in synonyms.items():
        if old in normalized and new not in normalized:
            normalized[new] = normalized.pop(old)

    for key in ("starting_materials", "reagents", "solvents"):
        value = normalized.get(key, [])
        if value is None:
            normalized[key] = []
        elif isinstance(value, str):
            normalized[key] = [value]
        elif not isinstance(value, list):
            normalized[key] = [str(value)]

    yield_value = normalized.get("yield_percent")
    if isinstance(yield_value, str):
        try:
            normalized["yield_percent"] = float(yield_value.replace("%", "").strip())
        except ValueError:
            normalized["yield_percent"] = None

    normalized.pop("mock", None)
    return normalized


def extract_synthesis_data(text: str, source_name: str | None = None) -> dict:
    if not text or not text.strip():
        raise ValueError("Текст документа пуст")

    client, provider = create_llm_client()
    prompt = f"""Проанализируй текст химического синтеза и извлеки только факты из текста.
Не догадывайся, не объединяй неоднозначные варианты и не возвращай markdown.
Верни объект JSON со всеми полями: description, starting_materials, reagents, solvents,
temperature, reaction_time, yield_percent.
Используй null для отсутствующего поля и arrays для starting_materials, reagents, solvents.

Текст:
{text[:20000]}
"""

    raw = _extract_json(client.generate(prompt))
    normalized = _normalize(raw)

    source = SourceReference(
        file_name=source_name or "unknown",
        excerpt=text[:500].strip() or None,
    )
    normalized["sources"] = [source.model_dump(exclude_none=True)]

    try:
        model = SynthesisData.model_validate(normalized)
    except ValidationError as exc:
        raise ValueError(f"LLM вернул данные в неверном формате: {exc}") from exc

    return {
        "provider": provider,
        "data": model.model_dump(exclude_none=True),
    }
