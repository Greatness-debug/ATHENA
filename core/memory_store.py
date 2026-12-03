
from __future__ import annotations

import json
import sqlite3

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class MemoryRecord:
    id: int
    content: str
    category: str
    tags: tuple[str, ...]
    importance: int
    created_at: str
    updated_at: str


class SQLiteMemoryStore:

    def __init__(self, db_path: str | Path | None = None):
        project_root = Path(__file__).resolve().parents[1]

        self.db_path = (
            Path(db_path)
            if db_path is not None
            else project_root / "memory" / "assistant_memory.sqlite3"
        )

        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize_database()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.db_path, timeout=10)
        connection.row_factory = sqlite3.Row

        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def _current_timestamp() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def _initialize_database(self) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    content TEXT NOT NULL,
                    category TEXT NOT NULL,
                    tags TEXT NOT NULL DEFAULT '[]',
                    importance INTEGER NOT NULL
                        CHECK (importance BETWEEN 1 AND 5),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_memories_updated
                ON memories(updated_at)
                """
            )

    def add_memory(
        self,
        content: str,
        category: str = "general",
        tags: Sequence[str] = (),
        importance: int = 3,
    ) -> int:

        if not isinstance(content, str) or not content.strip():
            raise ValueError("Memory content cannot be empty.")

        if not isinstance(category, str) or not category.strip():
            raise ValueError("Memory category cannot be empty.")

        if isinstance(tags, str) or not isinstance(tags, Sequence):
            raise TypeError("Tags must be a sequence of strings.")

        if any(not isinstance(tag, str) for tag in tags):
            raise TypeError("Every tag must be a string.")

        if (
            isinstance(importance, bool)
            or not isinstance(importance, int)
            or not 1 <= importance <= 5
        ):
            raise ValueError("Importance must be an integer from 1 to 5.")

        clean_tags = tuple(
            dict.fromkeys(
                tag.strip().lower()
                for tag in tags
                if tag.strip()
            )
        )

        timestamp = self._current_timestamp()

        with self._connection() as connection:
            cursor = connection.execute(
                """
                INSERT INTO memories (
                    content,
                    category,
                    tags,
                    importance,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    content.strip(),
                    category.strip().lower(),
                    json.dumps(clean_tags),
                    importance,
                    timestamp,
                    timestamp,
                ),
            )

            return int(cursor.lastrowid)

    def search_memories(
        self,
        query: str,
        category: str | None = None,
        limit: int = 10,
    ) -> list[MemoryRecord]:

        if not isinstance(query, str) or not query.strip():
            raise ValueError("Search query cannot be empty.")

        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("Limit must be an integer.")

        if not 1 <= limit <= 100:
            raise ValueError("Limit must be between 1 and 100.")

        if category is not None:
            if not isinstance(category, str) or not category.strip():
                raise ValueError("Category cannot be empty.")

        search_term = query.strip()
        sql = """
            SELECT *
            FROM memories
            WHERE (
                instr(lower(content), lower(?)) > 0
                OR instr(lower(category), lower(?)) > 0
                OR instr(lower(tags), lower(?)) > 0
            )
        """

        parameters: list[object] = [
            search_term,
            search_term,
            search_term,
        ]

        if category is not None:
            sql += " AND category = ?"
            parameters.append(category.strip().lower())

        sql += " ORDER BY updated_at DESC, id DESC LIMIT ?"
        parameters.append(limit)

        with self._connection() as connection:
            rows = connection.execute(sql, parameters).fetchall()

        return [self._row_to_record(row) for row in rows]

    def get_recent_memories(
        self,
        limit: int = 20,
    ) -> list[MemoryRecord]:

        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("Limit must be an integer.")

        if not 1 <= limit <= 100:
            raise ValueError("Limit must be between 1 and 100.")

        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT *
                FROM memories
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

        return [self._row_to_record(row) for row in rows]

    def count_memories(self) -> int:
        with self._connection() as connection:
            result = connection.execute(
                "SELECT COUNT(*) FROM memories"
            ).fetchone()

        return int(result[0])

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> MemoryRecord:
        return MemoryRecord(
            id=row["id"],
            content=row["content"],
            category=row["category"],
            tags=tuple(json.loads(row["tags"])),
            importance=row["importance"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
