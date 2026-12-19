"""Convert Ketcher structure blocks in a local Labo SQLite database."""

import argparse
import base64
import hashlib
import json
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory


TABLES = ("entries", "entry_revisions")


def has_ket_caption(source):
    ket = json.loads(source)
    return any(
        ket.get(node.get("$ref"), node).get("type") == "text"
        for node in ket.get("root", {}).get("nodes", ())
    )


def structure_props(blocks, refresh_captions=False):
    for block in blocks:
        if block.get("type") == "chemStructure":
            props = block.get("props") or {}
            if props.get("ket") and (
                (refresh_captions and props.get("drawing") and has_ket_caption(props["ket"]))
                or (not refresh_captions and not props.get("drawing"))
            ):
                yield props
        yield from structure_props(block.get("children") or [], refresh_captions)


def convert(agent, ket, scratch):
    source = scratch / "source.ket"
    source.write_text(ket, encoding="utf-8")
    drawing = scratch / "drawing.molsketch"
    preview = scratch / "preview.svg"
    result = subprocess.run(
        ["node", str(agent), "--input", str(source), "--inspect", str(scratch / "inspect.json"),
         "--write", str(drawing), "--write", str(preview)],
        capture_output=True, text=True, timeout=60, check=False,
    )
    if result.returncode:
        identity = hashlib.sha256(ket.encode("utf-8")).hexdigest()[:12]
        error = next(iter(result.stderr.splitlines()), "Unknown converter error")
        raise ValueError(f"Could not migrate KET {identity}: {error}")
    svg = preview.read_text(encoding="utf-8")
    data_url = "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode("ascii")
    return {"drawing": drawing.read_text(encoding="utf-8"), "svgPreview": svg, "url": data_url}


def migrate(database, agent, apply=False, refresh_captions=False):
    mode = "rw" if apply else "ro"
    uri = f"{database.resolve().as_uri()}?mode={mode}"
    with closing(sqlite3.connect(uri, uri=True)) as db, TemporaryDirectory() as directory:
        conversions = {}
        updates = []
        counts = dict.fromkeys(TABLES, 0)
        for table in TABLES:
            columns = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
            for column in ("content_blocks", "base_content_blocks"):
                if column != "content_blocks" and column not in columns:
                    continue
                assignments = f"{column} = ?"
                if table == "entries" and "version" in columns:
                    # A tab open before conversion must not be able to save over it.
                    assignments += ", version = version + 1"
                rows = db.execute(f"SELECT id, {column} FROM {table}")
                for row_id, source in rows:
                    blocks = json.loads(source) if source else None
                    changed = 0
                    for props in structure_props(blocks or [], refresh_captions):
                        ket = props["ket"]
                        if ket not in conversions:
                            conversions[ket] = convert(agent, ket, Path(directory))
                        converted = conversions[ket]
                        if any(props.get(key) != value for key, value in converted.items()):
                            props.update(converted)
                            changed += 1
                    if changed:
                        counts[table] += changed
                        after = json.dumps(blocks, ensure_ascii=False)
                        updates.append((table, column, assignments, row_id, source, after))

        if apply:
            with db:
                db.execute("BEGIN IMMEDIATE")
                for table, column, assignments, row_id, before, after in updates:
                    cursor = db.execute(
                        f"UPDATE {table} SET {assignments} WHERE id = ? AND {column} = ?",
                        (after, row_id, before),
                    )
                    if cursor.rowcount != 1:
                        raise ValueError("An entry changed during migration. Stop Labo and retry.")
        return counts, len(conversions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Path to the local labo.db")
    parser.add_argument("--agent", required=True, type=Path, help="Compiled Molsketch target/agent.js")
    parser.add_argument("--apply", action="store_true", help="Write the checked conversion to the database")
    parser.add_argument("--refresh-captions", action="store_true",
                        help="Re-render migrated drawings with captions from their retained KET source")
    args = parser.parse_args()
    if not args.agent.is_file():
        parser.error("Compile the Molsketch agent before running the migration.")
    try:
        counts, unique = migrate(args.database, args.agent.resolve(), args.apply, args.refresh_captions)
    except (ValueError, sqlite3.Error, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"{error}\n")
    action = "Migrated" if args.apply else "Checked"
    print(f"{action} {counts['entries']} current blocks and {counts['entry_revisions']} revision blocks ({unique} unique drawings).")


if __name__ == "__main__":
    main()
