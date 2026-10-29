import importlib.util
import sqlite3
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "sqlite_snapshot", Path(__file__).resolve().parent.parent / "scripts" / "sqlite_snapshot.py"
)
sqlite_snapshot = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sqlite_snapshot)


def test_snapshot_includes_uncheckpointed_wal_data(tmp_path):
    src_path = tmp_path / "live.db"
    live = sqlite3.connect(src_path)
    live.execute("PRAGMA journal_mode=WAL")
    live.execute("PRAGMA wal_autocheckpoint=0")  # keep writes in the WAL only
    live.execute("CREATE TABLE t (x TEXT)")
    live.execute("INSERT INTO t VALUES ('only-in-wal')")
    live.commit()
    assert (tmp_path / "live.db-wal").stat().st_size > 0

    dest_path = tmp_path / "snap.db"
    sqlite_snapshot.snapshot(str(src_path), str(dest_path))
    live.close()

    snap = sqlite3.connect(dest_path)
    assert snap.execute("SELECT x FROM t").fetchall() == [("only-in-wal",)]
    assert snap.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    assert not (tmp_path / "snap.db.tmp").exists()
