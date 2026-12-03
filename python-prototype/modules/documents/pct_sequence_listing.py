from __future__ import annotations

import re
from typing import Any
from xml.etree import ElementTree


_DOCTYPE = re.compile(
    r'<!DOCTYPE\s+ST26SequenceListing\s+PUBLIC\s+'
    r'"-//WIPO//DTD Sequence Listing 1\.3//EN"\s+'
    r'"ST26SequenceListing_V1_3\.dtd"\s*>',
    flags=re.IGNORECASE | re.DOTALL,
)


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def validate_st26_xml_precheck(content: bytes, filename: str = "") -> dict[str, Any]:
    """Run a bounded structural precheck; this is not full WIPO ST.26 validation."""
    errors: list[str] = []
    warnings = [
        "Это структурная предварительная проверка. Полная проверка DTD и всех правил WIPO ST.26 не выполняется; используйте WIPO Sequence Validator."
    ]
    if not isinstance(content, (bytes, bytearray)) or not content:
        return {
            "status": "failed",
            "filename": filename,
            "checks": [],
            "errors": ["XML-файл пуст или не передан в виде байтов."],
            "warnings": warnings,
            "sequence_count": 0,
        }

    try:
        xml_text = bytes(content).decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError:
        return {
            "status": "failed",
            "filename": filename,
            "checks": [],
            "errors": ["Файл не декодируется как UTF-8."],
            "warnings": warnings,
            "sequence_count": 0,
        }

    checks: list[dict[str, str]] = []
    declaration = xml_text.lstrip().splitlines()[0] if xml_text.lstrip().splitlines() else ""
    encoding_match = re.search(r"encoding\s*=\s*([^\s?]+)", declaration, flags=re.IGNORECASE)
    encoding_value = (
        encoding_match.group(1).strip('"').strip("'")
        if encoding_match else ""
    )
    if not declaration.startswith("<?xml"):
        errors.append("Отсутствует XML declaration в начале файла.")
    elif encoding_value.upper() != "UTF-8":
        errors.append('XML declaration должна указывать encoding="UTF-8".')
    else:
        checks.append({"check": "xml_declaration_utf8", "status": "passed"})

    if re.search(r"<!ENTITY\b", xml_text, flags=re.IGNORECASE):
        errors.append("В XML обнаружено объявление ENTITY; оно не принимается предварительной проверкой.")
    if not _DOCTYPE.search(xml_text):
        errors.append(
            "Не найден ожидаемый DOCTYPE WIPO ST.26 1.3 "
            "(ST26SequenceListing_V1_3.dtd)."
        )
    else:
        checks.append({"check": "wipo_doctype", "status": "passed"})

    try:
        root = ElementTree.fromstring(xml_text)
    except ElementTree.ParseError as exc:
        errors.append(f"XML не является корректно сформированным: {exc}.")
        root = None

    sequence_count = 0
    if root is not None:
        if _local_name(root.tag) != "ST26SequenceListing":
            errors.append("Корневой элемент должен называться ST26SequenceListing.")
        else:
            checks.append({"check": "root_element", "status": "passed"})

        dtd_version = str(root.attrib.get("dtdVersion") or "")
        if dtd_version != "V1_3":
            errors.append(
                f'Ожидается атрибут dtdVersion="V1_3"; получено: {dtd_version or "пусто"}.'
            )
        else:
            checks.append({"check": "dtd_version", "status": "passed"})

        children = {_local_name(child.tag): child for child in root}
        sequence_nodes = [
            child for child in root
            if _local_name(child.tag) == "SequenceData"
        ]
        sequence_count = len(sequence_nodes)
        if sequence_count < 1:
            errors.append("В Sequence Listing должна присутствовать хотя бы одна SequenceData.")
        else:
            checks.append({"check": "sequence_data", "status": "passed"})

        quantity_node = children.get("SequenceTotalQuantity")
        if quantity_node is None:
            errors.append("Отсутствует элемент SequenceTotalQuantity.")
        else:
            try:
                declared_quantity = int((quantity_node.text or "").strip())
                if declared_quantity != sequence_count:
                    errors.append(
                        "SequenceTotalQuantity не совпадает с числом элементов SequenceData."
                    )
                else:
                    checks.append({"check": "sequence_total_quantity", "status": "passed"})
            except ValueError:
                errors.append("SequenceTotalQuantity должно содержать целое число.")

    return {
        "status": "failed" if errors else "precheck_passed",
        "filename": filename,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
        "sequence_count": sequence_count,
        "validation_scope": "utf8_xml_doctype_root_dtd_version_sequence_count",
    }
