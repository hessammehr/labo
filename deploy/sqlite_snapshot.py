#!/usr/bin/env python3
"""Write a transactionally consistent copy of a live SQLite database.

Copying labo.db with a file-level tool (restic, rsync, cp) while the server is
running can capture a torn or WAL-incomplete state. SQLite's online backup API
produces a consistent snapshot instead. Stdlib only, so it can run from a
systemd unit with the system python3:

    python3 sqlite_snapshot.py /storage/data/labo/labo.db /storage/data/labo/labo-backup.db
"""

import os
import sqlite3
import sys


def snapshot(src_path: str, dest_path: str) -> None:
    tmp_path = dest_path + ".tmp"
    if os.path.exists(tmp_path):
        os.remove(tmp_path)
    src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
    dest = sqlite3.connect(tmp_path)
    try:
        src.backup(dest)
        dest.execute("PRAGMA journal_mode=DELETE")  # self-contained single file
        if dest.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("integrity_check failed on snapshot")
    finally:
        dest.close()
        src.close()
    os.replace(tmp_path, dest_path)  # atomic: never leave a half-written snapshot


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(f"usage: {sys.argv[0]} SRC_DB DEST_DB")
    snapshot(sys.argv[1], sys.argv[2])
