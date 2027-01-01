"""SQLite-backed temporal fact store."""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import UTC, date, datetime
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field, model_validator

_FACT_KEY_SEPARATOR = "\x1f"


class TemporalFactCategory(str, Enum):
    """Category for temporal memory facts."""

    STATUS = "status"
    DEPENDENCY = "dependency"
    DECISION = "decision"
    CONSTRAINT = "constraint"
    PREFERENCE = "preference"


def fact_id(
    category: TemporalFactCategory,
    subject: str,
    predicate: str,
    object_value: str,
) -> str:
    """Return deterministic fact id for logical identity fields."""
    key = _FACT_KEY_SEPARATOR.join([category.value, subject, predicate, object_value])
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _utc_now_iso() -> str:
    """Return UTC timestamp in ISO-8601 format."""
    return datetime.now(UTC).isoformat(timespec="seconds")


class TemporalFact(BaseModel):
    """Temporal memory fact row."""

    id: str | None = None
    category: TemporalFactCategory
    subject: str
    predicate: str
    object: str
    valid_from: str
    valid_to: str | None = None
    source_file: str
    source_line: int
    created_at: str = Field(default_factory=_utc_now_iso)
    recorded_on: str | None = None
    source_sha256: str | None = None
    record_id: str | None = None

    @model_validator(mode="after")
    def _ensure_id(self) -> TemporalFact:
        if self.id:
            return self
        self.id = fact_id(
            category=self.category,
            subject=self.subject,
            predicate=self.predicate,
            object_value=self.object,
        )
        if self.record_id is not None:
            self.id = hashlib.sha256(
                _FACT_KEY_SEPARATOR.join(
                    [self.id, self.record_id, self.valid_from]
                ).encode()
            ).hexdigest()
        return self


class TemporalMemoryStore:
    """SQLite temporal store with validity-window queries."""

    _CREATE_SQL = """
    CREATE TABLE IF NOT EXISTS memory_facts (
        id TEXT PRIMARY KEY,
        category TEXT NOT NULL,
        subject TEXT NOT NULL,
        predicate TEXT NOT NULL,
        object TEXT NOT NULL,
        valid_from TEXT NOT NULL,
        valid_to TEXT,
        source_file TEXT NOT NULL,
        source_line INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        recorded_on TEXT,
        source_sha256 TEXT,
        record_id TEXT
    )
    """

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self._db_path) as connection:
            _ = connection.execute("BEGIN IMMEDIATE")
            _ = connection.execute(self._CREATE_SQL)
            self._migrate_provenance(connection)
            connection.commit()

    @staticmethod
    def _migrate_provenance(connection: sqlite3.Connection) -> None:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(memory_facts)")
        }
        for column in ("recorded_on", "source_sha256", "record_id"):
            if column not in columns:
                _ = connection.execute(
                    f"ALTER TABLE memory_facts ADD COLUMN {column} TEXT"
                )

    _INSERT_SQL = """
        INSERT OR IGNORE INTO memory_facts (
            id, category, subject, predicate, object, valid_from, valid_to,
            source_file, source_line, created_at, recorded_on, source_sha256, record_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """

    @staticmethod
    def _values(fact: TemporalFact) -> tuple[object, ...]:
        return (
            fact.id,
            fact.category.value,
            fact.subject,
            fact.predicate,
            fact.object,
            fact.valid_from,
            fact.valid_to,
            fact.source_file,
            fact.source_line,
            fact.created_at,
            fact.recorded_on,
            fact.source_sha256,
            fact.record_id,
        )

    @staticmethod
    def _recurrence(connection: sqlite3.Connection, fact: TemporalFact) -> TemporalFact:
        if fact.record_id is not None:
            return fact
        if (
            fact.category == TemporalFactCategory.STATUS
            and fact.predicate == "completed"
        ):
            return TemporalMemoryStore._completion_identity(connection, fact)
        existing = connection.execute(
            "SELECT valid_from, valid_to FROM memory_facts WHERE id=?", (fact.id,)
        ).fetchone()
        if existing is None or existing[1] is None or fact.valid_from < existing[1]:
            return fact
        if fact.valid_to is None:
            open_value = connection.execute(
                """SELECT id FROM memory_facts WHERE category=? AND subject=? AND predicate=?
                AND object=? AND valid_to IS NULL AND record_id IS NULL""",
                (fact.category.value, fact.subject, fact.predicate, fact.object),
            ).fetchone()
            if open_value is not None:
                return fact.model_copy(update={"id": open_value[0]})
        # AI: An explicitly ended logical fact can recur without replacing its first interval.
        key = f"{fact.id}:{fact.valid_from}"
        return fact.model_copy(update={"id": hashlib.sha256(key.encode()).hexdigest()})

    @staticmethod
    def _completion_identity(
        connection: sqlite3.Connection, fact: TemporalFact
    ) -> TemporalFact:
        existing_event = connection.execute(
            """SELECT id FROM memory_facts WHERE category='status' AND predicate='completed'
            AND subject=? AND valid_from=? AND source_file=? AND source_line=?""",
            (fact.subject, fact.valid_from, fact.source_file, fact.source_line),
        ).fetchone()
        if existing_event is not None:
            return fact.model_copy(update={"id": existing_event[0]})
        key = f"{fact.id}:{fact.valid_from}:{fact.source_file}:{fact.source_line}"
        return fact.model_copy(update={"id": hashlib.sha256(key.encode()).hexdigest()})

    def add_fact(self, fact: TemporalFact) -> None:
        if (
            fact.category
            not in {TemporalFactCategory.STATUS, TemporalFactCategory.DEPENDENCY}
            or fact.record_id is not None
        ):
            raise ValueError(
                "Reviewed decisions must be rebuilt from the canonical document"
            )
        with sqlite3.connect(self._db_path) as connection:
            _ = connection.execute("BEGIN IMMEDIATE")
            effective = self._recurrence(connection, fact)
            _ = connection.execute(self._INSERT_SQL, self._values(effective))
            connection.commit()

    def replace_reviewed(self, facts: list[TemporalFact]) -> None:
        """Replace only derived reviewed facts, never legacy observations."""
        if any(
            fact.record_id is None
            or fact.source_sha256 is None
            or fact.category
            in {TemporalFactCategory.STATUS, TemporalFactCategory.DEPENDENCY}
            for fact in facts
        ):
            raise ValueError(
                "Reviewed facts require record identity and source evidence"
            )
        with sqlite3.connect(self._db_path) as connection:
            _ = connection.execute("BEGIN IMMEDIATE")
            expected = sorted(
                (self._values(fact) for fact in facts), key=lambda row: str(row[0])
            )
            existing = connection.execute(
                "SELECT * FROM memory_facts WHERE record_id IS NOT NULL OR category IN ('decision', 'constraint', 'preference') ORDER BY id"
            ).fetchall()
            if existing == expected:
                return
            _ = connection.execute(
                "DELETE FROM memory_facts WHERE record_id IS NOT NULL OR category IN ('decision', 'constraint', 'preference')"
            )
            # cspell:ignore executemany
            _ = connection.executemany(self._INSERT_SQL, expected)
            connection.commit()

    def invalidate(self, subject: str, predicate: str, object: str, ended: str) -> bool:
        query = """
        UPDATE memory_facts
        SET valid_to = ?
        WHERE subject = ? AND predicate = ? AND object = ? AND valid_to IS NULL
        AND record_id IS NULL AND valid_from <= ?
        """
        with sqlite3.connect(self._db_path) as connection:
            cursor = connection.execute(
                query, (ended, subject, predicate, object, ended)
            )
            connection.commit()
        return cursor.rowcount > 0

    def query_as_of(
        self,
        date: str,
        subject: str | None = None,
        category: TemporalFactCategory | None = None,
    ) -> list[TemporalFact]:
        filters = [
            "valid_from <= ?",
            "(valid_to IS NULL OR valid_to > ? OR (category = 'status' AND predicate = 'completed' AND valid_from = valid_to AND valid_from = ?))",
        ]
        params: list[str] = [date, date, date]
        if subject is not None:
            filters.append("subject = ?")
            params.append(subject)
        if category is not None:
            filters.append("category = ?")
            params.append(category.value)
        query = f"SELECT * FROM memory_facts WHERE {' AND '.join(filters)} ORDER BY category, subject, predicate, valid_from, id"
        with sqlite3.connect(self._db_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(query, params).fetchall()
        return [TemporalFact.model_validate(dict(row)) for row in rows]

    def current_facts(self, subject: str | None = None) -> list[TemporalFact]:
        today = date.today().isoformat()
        return self.query_as_of(date=today, subject=subject)

    def all_facts(
        self,
        subject: str | None = None,
        category: TemporalFactCategory | None = None,
    ) -> list[TemporalFact]:
        filters: list[str] = []
        params: list[str] = []
        if subject is not None:
            filters.append("subject = ?")
            params.append(subject)
        if category is not None:
            filters.append("category = ?")
            params.append(category.value)
        where = f" WHERE {' AND '.join(filters)}" if filters else ""
        query = (
            "SELECT * FROM memory_facts"
            + where
            + " ORDER BY category, subject, predicate, valid_from, id"
        )
        with sqlite3.connect(self._db_path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(query, params).fetchall()
        return [TemporalFact.model_validate(dict(row)) for row in rows]
