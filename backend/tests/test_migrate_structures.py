import json
import sqlite3
from contextlib import closing

from scripts import migrate_structures


def test_migration_invalidates_each_edited_entry_version_once(tmp_path, monkeypatch):
    database = tmp_path / "labo.db"
    agent = tmp_path / "agent.js"
    legacy = {"type": "chemStructure", "props": {"ket": "KET source"}}
    # Converted blocks can retain their obsolete KET after a later native edit.
    current = {
        "type": "chemStructure",
        "props": {"drawing": "Edited in Molsketch", "ket": "Obsolete KET"},
    }
    converted = {
        "drawing": "Molsketch source",
        "svgPreview": "<svg/>",
        "url": "data:image/svg+xml,",
    }
    monkeypatch.setattr(migrate_structures, "convert", lambda *_: converted)

    with closing(sqlite3.connect(database)) as db:
        db.executescript("""
            CREATE TABLE entries (id INTEGER PRIMARY KEY, version INTEGER, content_blocks JSON);
            CREATE TABLE entry_revisions (id INTEGER PRIMARY KEY, content_blocks JSON);
        """)
        with db:
            db.executemany(
                "INSERT INTO entries (id, version, content_blocks) VALUES (?, ?, ?)",
                [(1, 7, json.dumps([legacy, legacy])), (2, 3, json.dumps([current]))],
            )
            db.execute("INSERT INTO entry_revisions VALUES (1, ?)", (json.dumps([legacy]),))

        assert migrate_structures.migrate(database, agent) == (
            {"entries": 2, "entry_revisions": 1},
            1,
        )
        assert db.execute("SELECT version FROM entries WHERE id = 1").fetchone() == (7,)

        assert migrate_structures.migrate(database, agent, apply=True) == (
            {"entries": 2, "entry_revisions": 1},
            1,
        )
        assert migrate_structures.migrate(database, agent, apply=True) == (
            {"entries": 0, "entry_revisions": 0},
            0,
        )

        entries = db.execute("SELECT version, content_blocks FROM entries ORDER BY id").fetchall()
        old = db.execute("SELECT content_blocks FROM entry_revisions").fetchone()[0]
        assert [version for version, _ in entries] == [8, 3]
        assert json.loads(entries[1][1]) == [current]
        migrated = {"type": "chemStructure", "props": {"ket": "KET source", **converted}}
        assert json.loads(entries[0][1]) == [migrated, migrated]
        assert json.loads(old) == [migrated]
