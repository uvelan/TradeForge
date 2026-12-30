"""Each API test must receive an independent, production-equivalent blank store."""
from research_backend.app import db


def test_client_template_matches_cold_start(tmp_path, monkeypatch, pristine_client_schema):
    dumps = []
    for name in ("cold", "first", "second"):
        path = tmp_path / (name + ".sqlite3")
        if name != "cold":
            path.write_bytes(pristine_client_schema)
        monkeypatch.setattr(db, "DATABASE", path)
        db.initialize()
        with db.transaction() as conn:
            assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
            assert conn.execute("PRAGMA synchronous").fetchone()[0] == 2
            assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert not conn.execute("PRAGMA foreign_key_check").fetchall()
            dumps.append(list(conn.iterdump()))
            conn.execute("CREATE TABLE isolation_probe(id INTEGER)")
    assert dumps[0] == dumps[1] == dumps[2]
