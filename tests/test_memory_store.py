
import pytest

from core.memory_store import SQLiteMemoryStore


def test_add_memory(tmp_path):
    store = SQLiteMemoryStore(tmp_path / "test_memory.db")

    memory_id = store.add_memory(
        content="I am building ATHENA.",
        category="project",
        tags=["ATHENA", "development"],
        importance=5,
    )

    assert memory_id == 1
    assert store.count_memories() == 1


def test_search_memory(tmp_path):
    store = SQLiteMemoryStore(tmp_path / "test_memory.db")

    store.add_memory(
        content="My preferred programming language is Python.",
        category="preference",
        tags=["coding"],
        importance=4,
    )

    results = store.search_memories("Python")

    assert len(results) == 1
    assert results[0].category == "preference"
    assert "Python" in results[0].content


def test_search_by_category(tmp_path):
    store = SQLiteMemoryStore(tmp_path / "test_memory.db")

    store.add_memory(
        content="Building an AI assistant.",
        category="project",
    )

    store.add_memory(
        content="Learning programming.",
        category="education",
    )

    results = store.search_memories(
        "learning",
        category="education",
    )

    assert len(results) == 1
    assert results[0].category == "education"


def test_recent_memories(tmp_path):
    store = SQLiteMemoryStore(tmp_path / "test_memory.db")

    store.add_memory("First memory")
    store.add_memory("Second memory")

    results = store.get_recent_memories()

    assert len(results) == 2
    assert results[0].content == "Second memory"


def test_memory_persists(tmp_path):
    database = tmp_path / "test_memory.db"

    first_store = SQLiteMemoryStore(database)
    first_store.add_memory("ATHENA must remember this.")

    second_store = SQLiteMemoryStore(database)

    assert second_store.count_memories() == 1


def test_reject_empty_memory(tmp_path):
    store = SQLiteMemoryStore(tmp_path / "test_memory.db")

    with pytest.raises(ValueError):
        store.add_memory("")


def test_reject_invalid_importance(tmp_path):
    store = SQLiteMemoryStore(tmp_path / "test_memory.db")

    with pytest.raises(ValueError):
        store.add_memory(
            content="Test memory",
            importance=10,
        )
