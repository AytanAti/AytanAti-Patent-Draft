from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from modules.schemas import BiologicalActivity, CharacterizationData, CompoundRecord, SynthesisData


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_ROOT = PROJECT_ROOT / "data"
DATABASE_PATH = DATA_ROOT / "processed" / "patent_ai.sqlite3"
INPUT_ROOT = DATA_ROOT / "input"
SUPPORTED_EXTENSIONS = {"sdf", "csv", "xlsx", "pdf", "docx", "png", "jpg", "jpeg", "xml"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def _connect(db_path: str | Path = DATABASE_PATH) -> Iterator[sqlite3.Connection]:
    """Open a SQLite connection with foreign-key checks and transaction handling."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def init_db(db_path: str | Path = DATABASE_PATH) -> None:
    """Create the local database schema if it does not exist."""
    with _connect(db_path) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'draft',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS project_files (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                original_name TEXT NOT NULL,
                extension TEXT NOT NULL,
                mime_type TEXT,
                stored_path TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                sha256 TEXT NOT NULL,
                record_count INTEGER,
                processing_status TEXT NOT NULL DEFAULT 'uploaded',
                error_message TEXT,
                uploaded_at TEXT NOT NULL,
                UNIQUE(project_id, sha256)
            );

            CREATE TABLE IF NOT EXISTS extraction_results (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                file_id TEXT REFERENCES project_files(id) ON DELETE SET NULL,
                extraction_type TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'success',
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS compound_records (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                compound_number INTEGER NOT NULL,
                compound_id TEXT NOT NULL,
                canonical_smiles TEXT,
                inchi_key TEXT,
                validation_status TEXT NOT NULL DEFAULT 'not_reviewed',
                record_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, compound_number),
                UNIQUE(project_id, compound_id)
            );

            CREATE TABLE IF NOT EXISTS research_facts (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                extraction_result_id TEXT NOT NULL REFERENCES extraction_results(id) ON DELETE CASCADE,
                file_id TEXT REFERENCES project_files(id) ON DELETE SET NULL,
                category TEXT NOT NULL CHECK (
                    category IN ('synthesis', 'characterization', 'biological_activity')
                ),
                ordinal INTEGER NOT NULL,
                fact_json TEXT NOT NULL,
                review_status TEXT NOT NULL DEFAULT 'pending',
                match_status TEXT NOT NULL DEFAULT 'unmatched',
                matched_compound_record_id TEXT REFERENCES compound_records(id) ON DELETE SET NULL,
                match_reason TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(extraction_result_id, category, ordinal)
            );

            CREATE INDEX IF NOT EXISTS idx_research_facts_project_status
                ON research_facts(project_id, review_status, category);
            CREATE INDEX IF NOT EXISTS idx_research_facts_extraction
                ON research_facts(extraction_result_id, category, ordinal);

            CREATE INDEX IF NOT EXISTS idx_compound_records_project
                ON compound_records(project_id, compound_number);
            CREATE INDEX IF NOT EXISTS idx_project_files_project
                ON project_files(project_id, uploaded_at DESC);
            CREATE INDEX IF NOT EXISTS idx_extraction_results_project
                ON extraction_results(project_id, created_at DESC);
            """
        )


def _as_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def create_project(
    name: str,
    description: str = "",
    db_path: str | Path = DATABASE_PATH,
) -> dict[str, Any]:
    """Create a project and return its persisted record."""
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Название проекта не может быть пустым")

    project_id = str(uuid.uuid4())
    now = _now()
    with _connect(db_path) as connection:
        connection.execute(
            """
            INSERT INTO projects (id, name, description, status, created_at, updated_at)
            VALUES (?, ?, ?, 'draft', ?, ?)
            """,
            (project_id, clean_name, description.strip(), now, now),
        )
        row = connection.execute(
            "SELECT * FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
    return dict(row)


def get_project(
    project_id: str,
    db_path: str | Path = DATABASE_PATH,
) -> dict[str, Any] | None:
    with _connect(db_path) as connection:
        row = connection.execute(
            "SELECT * FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
    return _as_dict(row)


def list_projects(db_path: str | Path = DATABASE_PATH) -> list[dict[str, Any]]:
    with _connect(db_path) as connection:
        rows = connection.execute(
            "SELECT * FROM projects ORDER BY updated_at DESC, name COLLATE NOCASE"
        ).fetchall()
    return [dict(row) for row in rows]


def update_project_status(
    project_id: str,
    status: str,
    db_path: str | Path = DATABASE_PATH,
) -> None:
    allowed = {"draft", "active", "completed", "archived"}
    if status not in allowed:
        raise ValueError(f"Недопустимый статус проекта: {status}")
    with _connect(db_path) as connection:
        cursor = connection.execute(
            "UPDATE projects SET status = ?, updated_at = ? WHERE id = ?",
            (status, _now(), project_id),
        )
        if cursor.rowcount == 0:
            raise ValueError("Проект не найден")


def add_project_file(
    project_id: str,
    original_name: str,
    content: bytes,
    mime_type: str | None = None,
    db_path: str | Path = DATABASE_PATH,
    storage_root: str | Path = INPUT_ROOT,
) -> tuple[dict[str, Any], bool]:
    """
    Save a source file under a generated safe filename.

    Returns (file_record, created). A duplicate with the same SHA-256 hash in
    the same project is not stored a second time.
    """
    if not content:
        raise ValueError("Нельзя сохранить пустой файл")

    extension = Path(original_name).suffix.lower().lstrip(".")
    if extension not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Неподдерживаемый формат файла: {extension or 'без расширения'}")

    digest = hashlib.sha256(content).hexdigest()
    root = Path(storage_root).resolve()

    with _connect(db_path) as connection:
        project = connection.execute(
            "SELECT id FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        if project is None:
            raise ValueError("Проект не найден")

        existing = connection.execute(
            "SELECT * FROM project_files WHERE project_id = ? AND sha256 = ?",
            (project_id, digest),
        ).fetchone()
        if existing is not None:
            return dict(existing), False

        file_id = str(uuid.uuid4())
        stored_name = f"{file_id}.{extension}" if extension else file_id
        stored_path = f"{project_id}/{stored_name}"
        destination = (root / stored_path).resolve()
        if not destination.is_relative_to(root):
            raise ValueError("Недопустимый путь к файлу")

        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)

        now = _now()
        try:
            connection.execute(
                """
                INSERT INTO project_files (
                    id, project_id, original_name, extension, mime_type,
                    stored_path, size_bytes, sha256, processing_status, uploaded_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'uploaded', ?)
                """,
                (
                    file_id,
                    project_id,
                    Path(original_name).name,
                    extension,
                    mime_type,
                    stored_path,
                    len(content),
                    digest,
                    now,
                ),
            )
            connection.execute(
                """
                UPDATE projects
                SET updated_at = ?,
                    status = CASE WHEN status = 'draft' THEN 'active' ELSE status END
                WHERE id = ?
                """,
                (now, project_id),
            )
            row = connection.execute(
                "SELECT * FROM project_files WHERE id = ?", (file_id,)
            ).fetchone()
        except Exception:
            destination.unlink(missing_ok=True)
            raise

    return dict(row), True


def list_project_files(
    project_id: str,
    db_path: str | Path = DATABASE_PATH,
) -> list[dict[str, Any]]:
    with _connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT * FROM project_files
            WHERE project_id = ?
            ORDER BY uploaded_at DESC, original_name COLLATE NOCASE
            """,
            (project_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_project_file(
    file_id: str,
    db_path: str | Path = DATABASE_PATH,
) -> dict[str, Any] | None:
    with _connect(db_path) as connection:
        row = connection.execute(
            "SELECT * FROM project_files WHERE id = ?", (file_id,)
        ).fetchone()
    return _as_dict(row)


def get_project_file_path(
    file_id: str,
    db_path: str | Path = DATABASE_PATH,
    storage_root: str | Path = INPUT_ROOT,
) -> Path:
    file_record = get_project_file(file_id, db_path=db_path)
    if file_record is None:
        raise ValueError("Файл проекта не найден")

    root = Path(storage_root).resolve()
    path = (root / file_record["stored_path"]).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Недопустимый путь к файлу")
    if not path.is_file():
        raise FileNotFoundError("Файл отсутствует в локальном хранилище")
    return path


def update_project_file_status(
    file_id: str,
    processing_status: str,
    record_count: int | None = None,
    error_message: str | None = None,
    db_path: str | Path = DATABASE_PATH,
) -> None:
    allowed = {"uploaded", "processing", "processed", "failed"}
    if processing_status not in allowed:
        raise ValueError(f"Недопустимый статус обработки: {processing_status}")

    with _connect(db_path) as connection:
        cursor = connection.execute(
            """
            UPDATE project_files
            SET processing_status = ?, record_count = ?, error_message = ?
            WHERE id = ?
            """,
            (processing_status, record_count, error_message, file_id),
        )
        if cursor.rowcount == 0:
            raise ValueError("Файл проекта не найден")
        connection.execute(
            """
            UPDATE projects
            SET updated_at = ?
            WHERE id = (SELECT project_id FROM project_files WHERE id = ?)
            """,
            (_now(), file_id),
        )


def add_extraction_result(
    project_id: str,
    file_id: str | None,
    extraction_type: str,
    result: dict[str, Any],
    status: str = "success",
    db_path: str | Path = DATABASE_PATH,
) -> dict[str, Any]:
    result_id = str(uuid.uuid4())
    created_at = _now()
    result_json = json.dumps(result, ensure_ascii=False, default=str)
    with _connect(db_path) as connection:
        project = connection.execute(
            "SELECT id FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        if project is None:
            raise ValueError("Проект не найден")

        if file_id is not None:
            source_file = connection.execute(
                "SELECT project_id FROM project_files WHERE id = ?", (file_id,)
            ).fetchone()
            if source_file is None or source_file["project_id"] != project_id:
                raise ValueError("Файл не найден в указанном проекте")

        connection.execute(
            """
            INSERT INTO extraction_results (
                id, project_id, file_id, extraction_type, status, result_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                result_id,
                project_id,
                file_id,
                extraction_type,
                status,
                result_json,
                created_at,
            ),
        )
        row = connection.execute(
            "SELECT * FROM extraction_results WHERE id = ?", (result_id,)
        ).fetchone()
        connection.execute(
            "UPDATE projects SET updated_at = ? WHERE id = ?",
            (created_at, project_id),
        )

    record = dict(row)
    record["result"] = json.loads(record.pop("result_json"))
    return record


def list_extraction_results(
    project_id: str,
    file_id: str | None = None,
    extraction_type: str | None = None,
    limit: int = 50,
    db_path: str | Path = DATABASE_PATH,
) -> list[dict[str, Any]]:
    query = "SELECT * FROM extraction_results WHERE project_id = ?"
    params: list[Any] = [project_id]
    if file_id is not None:
        query += " AND file_id = ?"
        params.append(file_id)
    if extraction_type is not None:
        query += " AND extraction_type = ?"
        params.append(extraction_type)
    query += " ORDER BY created_at DESC LIMIT ?"
    params.append(max(1, min(int(limit), 500)))

    with _connect(db_path) as connection:
        rows = connection.execute(query, params).fetchall()

    results = []
    for row in rows:
        record = dict(row)
        record["result"] = json.loads(record.pop("result_json"))
        results.append(record)
    return results


def get_project_stats(
    project_id: str,
    db_path: str | Path = DATABASE_PATH,
) -> dict[str, int]:
    with _connect(db_path) as connection:
        file_stats = connection.execute(
            """
            SELECT
                COUNT(*) AS file_count,
                COALESCE(SUM(
                    CASE WHEN extension = 'sdf'
                         THEN COALESCE(record_count, 0) ELSE 0 END
                ), 0) AS sdf_records,
                COALESCE(SUM(
                    CASE WHEN extension IN ('csv', 'xlsx')
                         THEN COALESCE(record_count, 0) ELSE 0 END
                ), 0) AS table_rows,
                COALESCE(SUM(
                    CASE WHEN processing_status = 'processed' THEN 1 ELSE 0 END
                ), 0) AS processed_files,
                COALESCE(SUM(
                    CASE WHEN processing_status = 'failed' THEN 1 ELSE 0 END
                ), 0) AS failed_files
            FROM project_files WHERE project_id = ?
            """,
            (project_id,),
        ).fetchone()

        extraction_count = connection.execute(
            """
            SELECT COUNT(*) AS value
            FROM extraction_results
            WHERE project_id = ? AND status = 'success'
            """,
            (project_id,),
        ).fetchone()["value"]

    with _connect(db_path) as connection:
        compound_stats = connection.execute(
            """
            SELECT
                COUNT(*) AS compound_records,
                COALESCE(SUM(
                    CASE WHEN validation_status = 'not_reviewed' THEN 1 ELSE 0 END
                ), 0) AS compounds_pending_review
            FROM compound_records
            WHERE project_id = ?
            """,
            (project_id,),
        ).fetchone()

    stats = dict(file_stats)
    stats.update(dict(compound_stats))
    stats["successful_extractions"] = int(extraction_count)
    return {key: int(value or 0) for key, value in stats.items()}


def get_recent_project_files(
    project_id: str,
    limit: int = 5,
    db_path: str | Path = DATABASE_PATH,
) -> list[dict[str, Any]]:
    with _connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT * FROM project_files
            WHERE project_id = ?
            ORDER BY uploaded_at DESC
            LIMIT ?
            """,
            (project_id, max(1, min(int(limit), 100))),
        ).fetchall()
    return [dict(row) for row in rows]



def _iter_source_file_ids(value: Any) -> Iterator[str]:
    """Yield source file IDs found anywhere in a serialized CompoundRecord."""
    if isinstance(value, dict):
        file_id = value.get("file_id")
        if file_id:
            yield str(file_id)
        for child in value.values():
            yield from _iter_source_file_ids(child)
    elif isinstance(value, list):
        for child in value:
            yield from _iter_source_file_ids(child)


def save_compound_records(
    project_id: str,
    records: list[CompoundRecord | dict[str, Any]],
    db_path: str | Path = DATABASE_PATH,
) -> list[dict[str, Any]]:
    """Validate and atomically save records, assigning sequential project numbers.

    Source references that contain file_id must point to a file in the same project.
    Records are not automatically merged by SMILES: that decision requires a
    separate identity-resolution step and may need human review.
    """
    if not records:
        return []

    validated = [
        item if isinstance(item, CompoundRecord) else CompoundRecord.model_validate(item)
        for item in records
    ]

    init_db(db_path)
    now = _now()
    saved: list[dict[str, Any]] = []

    with _connect(db_path) as connection:
        project = connection.execute(
            "SELECT id FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        if project is None:
            raise ValueError("Проект не найден")

        next_number = connection.execute(
            "SELECT COALESCE(MAX(compound_number), 0) + 1 AS value "
            "FROM compound_records WHERE project_id = ?",
            (project_id,),
        ).fetchone()["value"]

        seen_compound_ids: set[str] = set()
        for item in validated:
            if item.compound_number is not None and item.compound_number != next_number:
                raise ValueError(
                    "Номер соединения назначается автоматически последовательно "
                    "в рамках проекта"
                )

            payload = item.model_dump(exclude_none=True)
            source_file_ids = set(_iter_source_file_ids(payload))
            for source_file_id in source_file_ids:
                source_file = connection.execute(
                    "SELECT project_id FROM project_files WHERE id = ?",
                    (source_file_id,),
                ).fetchone()
                if source_file is None or source_file["project_id"] != project_id:
                    raise ValueError(
                        "Источник соединения не найден в указанном проекте"
                    )

            compound_id = item.compound_id.strip() or f"CMP-{next_number:04d}"
            if compound_id in seen_compound_ids:
                raise ValueError(f"Повторяется идентификатор соединения: {compound_id}")
            existing = connection.execute(
                "SELECT 1 FROM compound_records WHERE project_id = ? AND compound_id = ?",
                (project_id, compound_id),
            ).fetchone()
            if existing is not None:
                raise ValueError(
                    f"Идентификатор соединения уже существует: {compound_id}"
                )
            seen_compound_ids.add(compound_id)

            normalized = item.model_copy(
                update={
                    "compound_id": compound_id,
                    "compound_number": int(next_number),
                }
            )
            normalized_payload = normalized.model_dump(
                exclude_none=True, mode="json"
            )
            record_id = str(uuid.uuid4())
            connection.execute(
                """
                INSERT INTO compound_records (
                    id, project_id, compound_number, compound_id,
                    canonical_smiles, inchi_key, validation_status,
                    record_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record_id,
                    project_id,
                    int(next_number),
                    compound_id,
                    normalized.structure.canonical_smiles,
                    normalized.structure.inchi_key,
                    normalized.validation_status,
                    json.dumps(normalized_payload, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            saved.append(
                {
                    "id": record_id,
                    "project_id": project_id,
                    "compound_number": int(next_number),
                    "compound_id": compound_id,
                    "validation_status": normalized.validation_status,
                    "record": normalized_payload,
                }
            )
            next_number += 1

        connection.execute(
            "UPDATE projects SET updated_at = ? WHERE id = ?",
            (now, project_id),
        )

    return saved


def save_compound_record(
    project_id: str,
    record: CompoundRecord | dict[str, Any],
    db_path: str | Path = DATABASE_PATH,
) -> dict[str, Any]:
    """Save one validated compound record and return its persisted representation."""
    return save_compound_records(project_id, [record], db_path=db_path)[0]


def list_compound_records(
    project_id: str,
    db_path: str | Path = DATABASE_PATH,
    limit: int = 5000,
) -> list[dict[str, Any]]:
    with _connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT id, project_id, compound_number, compound_id,
                   validation_status, record_json, created_at, updated_at
            FROM compound_records
            WHERE project_id = ?
            ORDER BY compound_number
            LIMIT ?
            """,
            (project_id, max(1, min(int(limit), 20000))),
        ).fetchall()

    return [
        {
            **{key: row[key] for key in (
                "id", "project_id", "compound_number", "compound_id",
                "validation_status", "created_at", "updated_at"
            )},
            "record": json.loads(row["record_json"]),
        }
        for row in rows
    ]


def get_compound_record(
    project_id: str,
    record_id: str,
    db_path: str | Path = DATABASE_PATH,
) -> dict[str, Any] | None:
    with _connect(db_path) as connection:
        row = connection.execute(
            """
            SELECT id, project_id, compound_number, compound_id,
                   validation_status, record_json, created_at, updated_at
            FROM compound_records
            WHERE project_id = ? AND id = ?
            """,
            (project_id, record_id),
        ).fetchone()
    if row is None:
        return None
    return {
        **{key: row[key] for key in (
            "id", "project_id", "compound_number", "compound_id",
            "validation_status", "created_at", "updated_at"
        )},
        "record": json.loads(row["record_json"]),
    }


def update_compound_validation_status(
    project_id: str,
    record_id: str,
    validation_status: str,
    db_path: str | Path = DATABASE_PATH,
) -> dict[str, Any]:
    """Update the human-review state of a compound record."""
    allowed = {"not_reviewed", "in_review", "verified", "rejected"}
    if validation_status not in allowed:
        raise ValueError(f"Недопустимый статус проверки: {validation_status}")

    with _connect(db_path) as connection:
        row = connection.execute(
            """
            SELECT record_json FROM compound_records
            WHERE project_id = ? AND id = ?
            """,
            (project_id, record_id),
        ).fetchone()
        if row is None:
            raise ValueError("Запись соединения не найдена в указанном проекте")

        payload = json.loads(row["record_json"])
        payload["validation_status"] = validation_status
        model = CompoundRecord.model_validate(payload)
        now = _now()
        connection.execute(
            """
            UPDATE compound_records
            SET validation_status = ?, record_json = ?, updated_at = ?
            WHERE project_id = ? AND id = ?
            """,
            (
                validation_status,
                json.dumps(
                    model.model_dump(exclude_none=True, mode="json"),
                    ensure_ascii=False,
                ),
                now,
                project_id,
                record_id,
            ),
        )

    result = get_compound_record(project_id, record_id, db_path=db_path)
    if result is None:
        raise RuntimeError("Не удалось получить обновлённую запись соединения")
    return result



def merge_compound_record(
    project_id: str,
    record_id: str,
    incoming: CompoundRecord | dict[str, Any],
    db_path: str | Path = DATABASE_PATH,
) -> dict[str, Any]:
    """Merge traceable non-conflicting facts into one existing compound record.

    Identity must already have been resolved by the caller. Structural fields
    are only filled when blank; source references and fact lists are appended
    without deleting existing observations.
    """
    model = (
        incoming if isinstance(incoming, CompoundRecord)
        else CompoundRecord.model_validate(incoming)
    )
    payload_in = model.model_dump(exclude_none=True, mode="json")
    source_file_ids = set(_iter_source_file_ids(payload_in))
    now = _now()

    with _connect(db_path) as connection:
        row = connection.execute(
            """
            SELECT record_json FROM compound_records
            WHERE project_id = ? AND id = ?
            """,
            (project_id, record_id),
        ).fetchone()
        if row is None:
            raise ValueError("Запись соединения не найдена в указанном проекте")

        for source_file_id in source_file_ids:
            source_file = connection.execute(
                "SELECT project_id FROM project_files WHERE id = ?",
                (source_file_id,),
            ).fetchone()
            if source_file is None or source_file["project_id"] != project_id:
                raise ValueError("Источник соединения не найден в указанном проекте")

        existing = CompoundRecord.model_validate(json.loads(row["record_json"]))
        existing_payload = existing.model_dump(exclude_none=True, mode="json")
        incoming_structure = payload_in.get("structure", {})
        existing_structure = existing_payload.setdefault("structure", {})

        for key in ("smiles", "canonical_smiles", "inchi_key", "formula", "molecular_weight"):
            new_value = incoming_structure.get(key)
            old_value = existing_structure.get(key)
            if new_value is not None and old_value is None:
                existing_structure[key] = new_value
            elif new_value is not None and old_value is not None and new_value != old_value:
                if key == "smiles":
                    existing_canonical = existing_structure.get("canonical_smiles")
                    incoming_canonical = incoming_structure.get("canonical_smiles")
                    if (
                        existing_canonical
                        and incoming_canonical
                        and existing_canonical == incoming_canonical
                    ):
                        # Preserve the first raw representation when canonical
                        # identity is equal; different SMILES strings may encode
                        # the same molecular graph.
                        continue
                raise ValueError(
                    f"Конфликт структуры при объединении поля {key}"
                )

        for key in ("original_ids", "sources", "synthesis", "characterization", "biological_activity"):
            old_values = existing_payload.setdefault(key, [])
            seen = {
                json.dumps(value, ensure_ascii=False, sort_keys=True)
                for value in old_values
            }
            for value in payload_in.get(key, []):
                marker = json.dumps(value, ensure_ascii=False, sort_keys=True)
                if marker not in seen:
                    old_values.append(value)
                    seen.add(marker)

        merged = CompoundRecord.model_validate(existing_payload)
        merged_json = json.dumps(
            merged.model_dump(exclude_none=True, mode="json"),
            ensure_ascii=False,
        )
        structure = merged.structure
        connection.execute(
            """
            UPDATE compound_records
            SET canonical_smiles = ?, inchi_key = ?, record_json = ?, updated_at = ?
            WHERE project_id = ? AND id = ?
            """,
            (
                structure.canonical_smiles,
                structure.inchi_key,
                merged_json,
                now,
                project_id,
                record_id,
            ),
        )
        connection.execute(
            "UPDATE projects SET updated_at = ? WHERE id = ?",
            (now, project_id),
        )

    result = get_compound_record(project_id, record_id, db_path=db_path)
    if result is None:
        raise RuntimeError("Не удалось получить объединённую запись соединения")
    return result


def _research_fact_identity_match(
    fact: dict[str, Any],
    compound_records: list[dict[str, Any]],
) -> tuple[str, str | None, str]:
    """Match only explicitly named compound identifiers; never infer identity."""
    from modules.integration.matching import normalize_identifier

    references = {
        normalize_identifier(fact.get(key))
        for key in ("compound_id", "compound_reference")
        if normalize_identifier(fact.get(key))
    }
    if not references:
        return "unmatched", None, "В извлечённом факте нет явного ID соединения."

    identifier_index: dict[str, set[str]] = {}
    for item in compound_records:
        payload = item.get("record") or {}
        identifiers = [item.get("compound_id"), *payload.get("original_ids", [])]
        for identifier in identifiers:
            normalized = normalize_identifier(identifier)
            if normalized:
                identifier_index.setdefault(normalized, set()).add(str(item["id"]))

    matched_groups = [
        identifier_index[reference]
        for reference in references
        if reference in identifier_index
    ]
    if not matched_groups:
        return "unmatched", None, "Точного совпадения по ID в реестре нет."

    union = set().union(*matched_groups)
    intersection = set.intersection(*matched_groups)
    if len(matched_groups) > 1 and not intersection:
        return (
            "conflict",
            None,
            "compound_id и compound_reference указывают на разные записи реестра.",
        )

    candidates = intersection if len(matched_groups) > 1 else union
    if len(candidates) != 1:
        return (
            "ambiguous",
            None,
            "Явный идентификатор соответствует нескольким записям реестра.",
        )

    candidate_id = next(iter(candidates))
    return "matched", candidate_id, "Найдено одно точное совпадение по ID."


def persist_research_facts(
    project_id: str,
    extraction_result_id: str,
    db_path: str | Path = DATABASE_PATH,
) -> list[dict[str, Any]]:
    """Persist each extracted document fact separately with provenance and match state."""
    models = {
        "synthesis": SynthesisData,
        "characterization": CharacterizationData,
        "biological_activity": BiologicalActivity,
    }
    init_db(db_path)
    now = _now()

    with _connect(db_path) as connection:
        extraction = connection.execute(
            """
            SELECT id, file_id, extraction_type, result_json
            FROM extraction_results
            WHERE project_id = ? AND id = ?
            """,
            (project_id, extraction_result_id),
        ).fetchone()
        if extraction is None:
            raise ValueError("Результат извлечения не найден в указанном проекте")
        if extraction["extraction_type"] != "document_research":
            raise ValueError("Можно сохранять факты только из document_research")

        project_file_id = extraction["file_id"]
        compounds = [
            {
                "id": row["id"],
                "compound_id": row["compound_id"],
                "record": json.loads(row["record_json"]),
            }
            for row in connection.execute(
                """
                SELECT id, compound_id, record_json
                FROM compound_records
                WHERE project_id = ?
                """,
                (project_id,),
            ).fetchall()
        ]

        extraction_data = json.loads(extraction["result_json"])
        data = extraction_data.get("data") or {}
        for category, model_class in models.items():
            items = data.get(category) or []
            if not isinstance(items, list):
                raise ValueError(f"Некорректный список фактов: {category}")

            for ordinal, raw_fact in enumerate(items):
                model = model_class.model_validate(raw_fact)
                fact_payload = model.model_dump(exclude_none=True, mode="json")

                for source in fact_payload.get("sources", []):
                    source_file_id = source.get("file_id")
                    if source_file_id:
                        source_file = connection.execute(
                            "SELECT project_id FROM project_files WHERE id = ?",
                            (source_file_id,),
                        ).fetchone()
                        if source_file is None or source_file["project_id"] != project_id:
                            raise ValueError(
                                "Источник научного факта не найден в указанном проекте"
                            )

                match_status, compound_record_id, match_reason = (
                    _research_fact_identity_match(fact_payload, compounds)
                )
                fact_id = str(uuid.uuid4())
                connection.execute(
                    """
                    INSERT OR IGNORE INTO research_facts (
                        id, project_id, extraction_result_id, file_id,
                        category, ordinal, fact_json, review_status,
                        match_status, matched_compound_record_id, match_reason,
                        created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?)
                    """,
                    (
                        fact_id,
                        project_id,
                        extraction_result_id,
                        project_file_id,
                        category,
                        ordinal,
                        json.dumps(fact_payload, ensure_ascii=False),
                        match_status,
                        compound_record_id,
                        match_reason,
                        now,
                        now,
                    ),
                )

        rows = connection.execute(
            """
            SELECT id FROM research_facts
            WHERE project_id = ? AND extraction_result_id = ?
            ORDER BY category, ordinal
            """,
            (project_id, extraction_result_id),
        ).fetchall()

    return list_research_facts(
        project_id,
        extraction_result_id=extraction_result_id,
        db_path=db_path,
    )


def list_research_facts(
    project_id: str,
    extraction_result_id: str | None = None,
    review_status: str | None = None,
    db_path: str | Path = DATABASE_PATH,
    limit: int = 5000,
) -> list[dict[str, Any]]:
    query = """
        SELECT
            facts.*,
            compounds.compound_id AS matched_compound_id,
            compounds.compound_number AS matched_compound_number
        FROM research_facts AS facts
        LEFT JOIN compound_records AS compounds
            ON compounds.id = facts.matched_compound_record_id
        WHERE facts.project_id = ?
    """
    params: list[Any] = [project_id]
    if extraction_result_id is not None:
        query += " AND facts.extraction_result_id = ?"
        params.append(extraction_result_id)
    if review_status is not None:
        query += " AND facts.review_status = ?"
        params.append(review_status)
    query += " ORDER BY facts.created_at DESC, facts.category, facts.ordinal LIMIT ?"
    params.append(max(1, min(int(limit), 20000)))

    with _connect(db_path) as connection:
        rows = connection.execute(query, params).fetchall()

    results = []
    for row in rows:
        item = dict(row)
        item["fact"] = json.loads(item.pop("fact_json"))
        results.append(item)
    return results


def review_research_fact(
    project_id: str,
    fact_id: str,
    review_status: str,
    matched_compound_record_id: str | None = None,
    db_path: str | Path = DATABASE_PATH,
) -> dict[str, Any]:
    """Record an expert decision; verified facts must be attached to a project compound."""
    allowed = {"pending", "verified", "rejected"}
    if review_status not in allowed:
        raise ValueError(f"Недопустимый статус проверки факта: {review_status}")

    models = {
        "synthesis": SynthesisData,
        "characterization": CharacterizationData,
        "biological_activity": BiologicalActivity,
    }
    now = _now()

    with _connect(db_path) as connection:
        fact_row = connection.execute(
            """
            SELECT * FROM research_facts
            WHERE project_id = ? AND id = ?
            """,
            (project_id, fact_id),
        ).fetchone()
        if fact_row is None:
            raise ValueError("Научный факт не найден в указанном проекте")

        current_status = fact_row["review_status"]
        if current_status in {"verified", "rejected"} and current_status != review_status:
            raise ValueError(
                "Решение по факту уже зафиксировано; создайте новую запись извлечения для повторной проверки"
            )

        target_compound_id = (
            matched_compound_record_id
            if matched_compound_record_id is not None
            else fact_row["matched_compound_record_id"]
        )
        match_status = fact_row["match_status"]
        match_reason = fact_row["match_reason"]

        if matched_compound_record_id is not None:
            target = connection.execute(
                """
                SELECT id, record_json FROM compound_records
                WHERE project_id = ? AND id = ?
                """,
                (project_id, matched_compound_record_id),
            ).fetchone()
            if target is None:
                raise ValueError("Выбранное соединение отсутствует в текущем проекте")
            if (
                fact_row["matched_compound_record_id"] is not None
                and fact_row["matched_compound_record_id"] != matched_compound_record_id
            ):
                match_status = "manual"
                match_reason = "Соединение назначено пользователем вручную."
            elif fact_row["matched_compound_record_id"] is None:
                match_status = "manual"
                match_reason = "Соединение назначено пользователем вручную."

        if review_status == "verified":
            if target_compound_id is None:
                raise ValueError(
                    "Для подтверждения факта сначала свяжите его с записью соединения"
                )
            target = connection.execute(
                """
                SELECT record_json FROM compound_records
                WHERE project_id = ? AND id = ?
                """,
                (project_id, target_compound_id),
            ).fetchone()
            if target is None:
                raise ValueError("Связанное соединение отсутствует в текущем проекте")

            category = fact_row["category"]
            fact_payload = json.loads(fact_row["fact_json"])
            fact_model = models[category].model_validate(fact_payload)
            compound_model = CompoundRecord.model_validate(
                json.loads(target["record_json"])
            )
            current_facts = list(getattr(compound_model, category))
            marker = json.dumps(
                fact_model.model_dump(exclude_none=True, mode="json"),
                ensure_ascii=False,
                sort_keys=True,
            )
            existing_markers = {
                json.dumps(
                    item.model_dump(exclude_none=True, mode="json"),
                    ensure_ascii=False,
                    sort_keys=True,
                )
                for item in current_facts
            }
            if marker not in existing_markers:
                current_facts.append(fact_model)
                compound_model = compound_model.model_copy(
                    update={category: current_facts}
                )
                connection.execute(
                    """
                    UPDATE compound_records
                    SET record_json = ?, updated_at = ?
                    WHERE project_id = ? AND id = ?
                    """,
                    (
                        json.dumps(
                            compound_model.model_dump(exclude_none=True, mode="json"),
                            ensure_ascii=False,
                        ),
                        now,
                        project_id,
                        target_compound_id,
                    ),
                )

        connection.execute(
            """
            UPDATE research_facts
            SET review_status = ?,
                match_status = ?,
                matched_compound_record_id = ?,
                match_reason = ?,
                updated_at = ?
            WHERE project_id = ? AND id = ?
            """,
            (
                review_status,
                match_status,
                target_compound_id,
                match_reason,
                now,
                project_id,
                fact_id,
            ),
        )

    result = next(
        (
            item for item in list_research_facts(
                project_id, db_path=db_path, limit=20000
            )
            if item["id"] == fact_id
        ),
        None,
    )
    if result is None:
        raise RuntimeError("Не удалось получить обновлённый научный факт")
    return result
