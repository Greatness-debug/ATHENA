import pytest

from core.audit_log import CENTRAL_AUDIT_LOG


@pytest.fixture(autouse=True)
def isolated_central_audit_log(tmp_path, monkeypatch):
    """Tests must never write into the real audit log."""
    monkeypatch.setattr(CENTRAL_AUDIT_LOG, "db_path", tmp_path / "central.sqlite3")
    monkeypatch.setattr(CENTRAL_AUDIT_LOG, "_pending", [])
