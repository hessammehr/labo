import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import app

# Use a single in-memory DB with shared cache so the test engine and all connections see the same tables
engine = create_engine(
    "sqlite:///file:test?mode=memory&cache=shared&uri=true",
    connect_args={"check_same_thread": False},
)
TestSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture(autouse=True)
def db():
    Base.metadata.create_all(bind=engine)
    session = TestSession()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def client(db):
    def _override():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = _override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _register(client, name="Alice", email="alice@example.com", password="secret123"):
    return client.post("/api/auth/register", json={"name": name, "email": email, "password": password})


def _login(client, email="alice@example.com", password="secret123"):
    """Login and return the client (cookies are set automatically on the TestClient)."""
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200
    return resp


class TestHealth:
    def test_health(self, client):
        assert client.get("/health").json() == {"status": "ok"}


class TestAuth:
    def test_register_and_login(self, client):
        resp = _register(client)
        assert resp.status_code == 201
        data = resp.json()
        assert data["email"] == "alice@example.com"
        assert data["role"] == "user"

        # Registration auto-logs in (sets cookie)
        me = client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json()["email"] == "alice@example.com"

    def test_login_sets_cookie(self, client):
        _register(client)
        # Clear cookies to test login flow
        client.cookies.clear()
        _login(client)
        me = client.get("/api/auth/me")
        assert me.status_code == 200

    def test_logout(self, client):
        _register(client)
        _login(client)
        resp = client.post("/api/auth/logout")
        assert resp.status_code == 204
        me = client.get("/api/auth/me")
        assert me.status_code == 401

    def test_duplicate_email(self, client):
        _register(client)
        resp = _register(client)
        assert resp.status_code == 409

    def test_bad_login(self, client):
        _register(client)
        resp = client.post("/api/auth/login", json={"email": "alice@example.com", "password": "wrong"})
        assert resp.status_code == 401

    def test_unauthenticated_access(self, client):
        resp = client.get("/api/auth/me")
        assert resp.status_code == 401


class TestApiKeys:
    def test_create_and_use(self, client):
        _register(client)
        _login(client)

        # Create API key
        resp = client.post("/api/auth/api-keys", json={"name": "Test Key"})
        assert resp.status_code == 201
        key_data = resp.json()
        assert key_data["name"] == "Test Key"
        raw_key = key_data["key"]
        assert raw_key.startswith("labo_")

        # List keys
        resp = client.get("/api/auth/api-keys")
        assert len(resp.json()) == 1

        # Use API key (clear cookies first)
        client.cookies.clear()
        me = client.get("/api/auth/me", headers={"X-API-Key": raw_key})
        assert me.status_code == 200
        assert me.json()["email"] == "alice@example.com"

    def test_revoke_key(self, client):
        _register(client)
        _login(client)

        resp = client.post("/api/auth/api-keys", json={"name": "Temp"})
        key_id = resp.json()["id"]
        raw_key = resp.json()["key"]

        # Revoke
        resp = client.delete(f"/api/auth/api-keys/{key_id}")
        assert resp.status_code == 204

        # Key no longer works
        client.cookies.clear()
        me = client.get("/api/auth/me", headers={"X-API-Key": raw_key})
        assert me.status_code == 401


class TestNotebooks:
    def test_crud(self, client):
        _register(client)
        _login(client)

        # Create
        resp = client.post("/api/notebooks/", json={"title": "Lab 1"})
        assert resp.status_code == 201
        nb = resp.json()
        nb_id = nb["id"]

        # List
        resp = client.get("/api/notebooks/")
        assert len(resp.json()) == 1

        # Get
        resp = client.get(f"/api/notebooks/{nb_id}")
        assert resp.json()["title"] == "Lab 1"

        # Update
        resp = client.patch(f"/api/notebooks/{nb_id}", json={"title": "Lab 1 (updated)"})
        assert resp.json()["title"] == "Lab 1 (updated)"

        # Delete
        resp = client.delete(f"/api/notebooks/{nb_id}")
        assert resp.status_code == 204


class TestEntries:
    def test_create_and_revisions(self, client):
        _register(client)
        _login(client)

        nb = client.post("/api/notebooks/", json={"title": "NB"}).json()
        nb_id = nb["id"]

        # Create entry
        resp = client.post(
            "/api/entries/",
            json={"notebook_id": nb_id, "title": "Exp 1", "content_blocks": [{"type": "text", "text": "hello"}]},
        )
        assert resp.status_code == 201
        entry = resp.json()
        entry_id = entry["id"]
        assert entry["version"] == 1

        # Auto-save (no checkpoint) → no revision
        resp = client.put(
            f"/api/entries/{entry_id}",
            json={"content_blocks": [{"type": "text", "text": "hello v2"}]},
        )
        assert resp.status_code == 200
        assert resp.json()["version"] == 2

        resp = client.get(f"/api/entries/{entry_id}/revisions")
        assert len(resp.json()) == 0

        # Checkpoint with no content change still records the current state
        # (autosave usually got there first) — revisions are states in time.
        resp = client.put(
            f"/api/entries/{entry_id}",
            json={"title": "Exp 1 (v2)", "checkpoint": True},
        )
        assert resp.json()["title"] == "Exp 1 (v2)"
        assert resp.json()["version"] == 3

        revisions = client.get(f"/api/entries/{entry_id}/revisions").json()
        assert [r["content_blocks"] for r in revisions] == [[{"type": "text", "text": "hello v2"}]]

        # Repeating it with nothing changed doesn't duplicate the revision.
        client.put(f"/api/entries/{entry_id}", json={"checkpoint": True})
        assert len(client.get(f"/api/entries/{entry_id}/revisions").json()) == 1

        # Checkpoint save with content → creates revision
        resp = client.put(
            f"/api/entries/{entry_id}",
            json={
                "content_blocks": [{"type": "text", "text": "hello v3"}],
                "checkpoint": True,
                "change_summary": "manual save",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["version"] == 4

        resp = client.get(f"/api/entries/{entry_id}/revisions")
        revisions = resp.json()
        assert len(revisions) == 2
        assert revisions[0]["kind"] == "manual"
        assert revisions[0]["change_summary"] == "manual save"
        # Revision stores the state *after* the checkpoint
        assert revisions[0]["content_blocks"] == [{"type": "text", "text": "hello v3"}]

    def test_auto_checkpoint_after_idle_gap(self, client, db):
        from datetime import timedelta
        from app.models import Entry, _utcnow

        _register(client)
        _login(client)

        nb = client.post("/api/notebooks/", json={"title": "NB"}).json()
        entry = client.post(
            "/api/entries/",
            json={
                "notebook_id": nb["id"],
                "title": "E",
                "content_blocks": [{"type": "text", "text": "v1"}],
            },
        ).json()
        entry_id = entry["id"]

        # Two back-to-back autosaves: continuous editing, no idle gap → no revisions.
        client.put(
            f"/api/entries/{entry_id}",
            json={"content_blocks": [{"type": "text", "text": "v2"}]},
        )
        client.put(
            f"/api/entries/{entry_id}",
            json={"content_blocks": [{"type": "text", "text": "v3"}]},
        )
        assert client.get(f"/api/entries/{entry_id}/revisions").json() == []

        # Simulate the user stepping away by backdating updated_at past the threshold.
        db_entry = db.query(Entry).filter(Entry.id == entry_id).first()
        db_entry.updated_at = _utcnow() - timedelta(minutes=15)
        db.commit()

        # Next autosave should snapshot the pre-update state ("v3") as an auto checkpoint.
        resp = client.put(
            f"/api/entries/{entry_id}",
            json={"content_blocks": [{"type": "text", "text": "v4"}]},
        )
        assert resp.status_code == 200

        revisions = client.get(f"/api/entries/{entry_id}/revisions").json()
        assert len(revisions) == 1
        assert revisions[0]["kind"] == "auto"
        assert revisions[0]["change_summary"] == ""
        assert revisions[0]["content_blocks"] == [{"type": "text", "text": "v3"}]

        # The autosave that just landed advanced updated_at, so an immediate
        # follow-up autosave must NOT create another revision.
        client.put(
            f"/api/entries/{entry_id}",
            json={"content_blocks": [{"type": "text", "text": "v5"}]},
        )
        assert len(client.get(f"/api/entries/{entry_id}/revisions").json()) == 1

    def test_auto_checkpoint_does_not_double_with_explicit_checkpoint(self, client, db):
        from datetime import timedelta
        from app.models import Entry, _utcnow

        _register(client)
        _login(client)

        nb = client.post("/api/notebooks/", json={"title": "NB"}).json()
        entry = client.post(
            "/api/entries/",
            json={
                "notebook_id": nb["id"],
                "title": "E",
                "content_blocks": [{"type": "text", "text": "v1"}],
            },
        ).json()
        entry_id = entry["id"]

        # Idle gap, then an explicit checkpoint: two distinct states are kept —
        # the one left behind before the break (auto) and the checkpoint.
        db_entry = db.query(Entry).filter(Entry.id == entry_id).first()
        db_entry.updated_at = _utcnow() - timedelta(minutes=15)
        db.commit()

        client.put(
            f"/api/entries/{entry_id}",
            json={
                "content_blocks": [{"type": "text", "text": "v2"}],
                "checkpoint": True,
                "change_summary": "manual",
            },
        )
        revisions = client.get(f"/api/entries/{entry_id}/revisions").json()
        assert [(r["kind"], r["content_blocks"][0]["text"]) for r in revisions] == [
            ("manual", "v2"),
            ("auto", "v1"),
        ]
        assert revisions[0]["change_summary"] == "manual"

    def test_rejects_stale_entry_update(self, client):
        _register(client)
        _login(client)

        nb = client.post("/api/notebooks/", json={"title": "NB"}).json()
        entry = client.post(
            "/api/entries/",
            json={"notebook_id": nb["id"], "title": "E", "content_blocks": [{"type": "text", "text": "v1"}]},
        ).json()
        entry_id = entry["id"]

        # User A snapshot version
        stale_version = entry["version"]

        # User B updates first
        resp = client.put(
            f"/api/entries/{entry_id}",
            json={"content_blocks": [{"type": "text", "text": "v2"}]},
        )
        assert resp.status_code == 200

        # User A attempts save with stale version
        resp = client.put(
            f"/api/entries/{entry_id}",
            json={
                "content_blocks": [{"type": "text", "text": "v3"}],
                "expected_version": stale_version,
            },
        )
        assert resp.status_code == 409
        detail = resp.json()["detail"]
        assert detail["message"] == "Entry was modified by someone else"
        assert "current_version" in detail

    def _diverged_entry(self, client):
        """Entry at v2 ('theirs') whose shared ancestor with 'mine' is v1."""
        _register(client)
        _login(client)
        nb = client.post("/api/notebooks/", json={"title": "NB"}).json()
        base = [{"type": "paragraph", "text": "base"}]
        entry = client.post(
            "/api/entries/",
            json={"notebook_id": nb["id"], "title": "E", "content_blocks": base},
        ).json()
        theirs = [{"type": "paragraph", "text": "theirs"}]
        client.put(f"/api/entries/{entry['id']}", json={"content_blocks": theirs})
        return entry, base, theirs

    def test_resolve_conflict_keep_mine_sets_theirs_aside(self, client):
        entry, base, theirs = self._diverged_entry(client)
        mine = [{"type": "paragraph", "text": "mine"}]
        resp = client.post(
            f"/api/entries/{entry['id']}/resolve-conflict",
            json={
                "choice": "mine",
                "title": "E-mine",
                "content_blocks": mine,
                "base_version": entry["version"],
                "base_content_blocks": base,
                "base_at": entry["updated_at"],
            },
        )
        assert resp.status_code == 200
        assert resp.json()["content_blocks"] == mine
        assert resp.json()["title"] == "E-mine"
        assert resp.json()["version"] == 3

        revs = client.get(f"/api/entries/{entry['id']}/revisions").json()
        conflict = [r for r in revs if r["kind"] == "conflict"]
        assert len(conflict) == 1
        assert conflict[0]["content_blocks"] == theirs
        assert conflict[0]["base_version"] == entry["version"]
        assert conflict[0]["base_content_blocks"] == base
        assert conflict[0]["base_at"] is not None

    def test_resolve_conflict_use_theirs_sets_mine_aside(self, client):
        entry, base, theirs = self._diverged_entry(client)
        mine = [{"type": "paragraph", "text": "mine"}]
        resp = client.post(
            f"/api/entries/{entry['id']}/resolve-conflict",
            json={"choice": "theirs", "content_blocks": mine, "base_version": 1, "base_content_blocks": base},
        )
        assert resp.status_code == 200
        assert resp.json()["content_blocks"] == theirs
        assert resp.json()["version"] == 2  # untouched

        revs = client.get(f"/api/entries/{entry['id']}/revisions").json()
        conflict = [r for r in revs if r["kind"] == "conflict"]
        assert [r["content_blocks"] for r in conflict] == [mine]

        # The set-aside version can be brought back via the normal restore.
        resp = client.post(f"/api/entries/{entry['id']}/revisions/{conflict[0]['id']}/restore")
        assert resp.json()["content_blocks"] == mine

    def test_conflict_is_logged_to_file(self, client):
        # Rejected saves must leave a persistent, timestamped trace.
        import logging

        from app.core.config import settings

        _register(client)
        _login(client)
        nb = client.post("/api/notebooks/", json={"title": "NB"}).json()
        entry = client.post(
            "/api/entries/",
            json={"notebook_id": nb["id"], "title": "E", "content_blocks": []},
        ).json()
        client.put(f"/api/entries/{entry['id']}", json={"title": "E2"})
        resp = client.put(
            f"/api/entries/{entry['id']}",
            json={"title": "E3", "expected_version": entry["version"]},
        )
        assert resp.status_code == 409

        for h in logging.getLogger("app").handlers:
            h.flush()
        log = (settings.data_dir / "logs" / "labo.log").read_text()
        assert f"Save conflict: entry={entry['id']}" in log

    def test_stale_noop_update_is_accepted(self, client):
        _register(client)
        _login(client)

        nb = client.post("/api/notebooks/", json={"title": "NB"}).json()
        entry = client.post(
            "/api/entries/",
            json={"notebook_id": nb["id"], "title": "E", "content_blocks": [{"type": "text", "text": "v1"}]},
        ).json()
        entry_id = entry["id"]
        stale_version = entry["version"]

        # Another session updates first
        resp = client.put(
            f"/api/entries/{entry_id}",
            json={"content_blocks": [{"type": "text", "text": "v2"}]},
        )
        assert resp.status_code == 200
        assert resp.json()["version"] == 2

        # Stale expected_version, but request is a no-op against current data.
        resp = client.put(
            f"/api/entries/{entry_id}",
            json={
                "content_blocks": [{"type": "text", "text": "v2"}],
                "expected_version": stale_version,
            },
        )
        assert resp.status_code == 200
        assert resp.json()["version"] == 2

    def test_seal_records_state_once(self, client):
        _register(client)
        _login(client)
        nb = client.post("/api/notebooks/", json={"title": "NB"}).json()
        entry = client.post(
            "/api/entries/",
            json={"notebook_id": nb["id"], "title": "E", "content_blocks": [{"type": "text", "text": "v1"}]},
        ).json()
        url = f"/api/entries/{entry['id']}"

        # Seal alone (editor closed after autosave) records the current state.
        resp = client.put(url, json={"seal": True})
        assert resp.status_code == 200 and resp.json()["version"] == 1
        # Seal with content (closed before autosave) saves and records it.
        client.put(
            url,
            json={"content_blocks": [{"type": "text", "text": "v2"}], "seal": True, "expected_version": 1},
        )
        # Sealing again without changes is a no-op.
        client.put(url, json={"seal": True})
        revisions = client.get(f"{url}/revisions").json()
        assert [(r["kind"], r["content_blocks"][0]["text"]) for r in revisions] == [
            ("auto", "v2"),
            ("auto", "v1"),
        ]

        # A stale sealed save is rejected like any other and records nothing.
        resp = client.put(
            url,
            json={"content_blocks": [{"type": "text", "text": "v3"}], "seal": True, "expected_version": 1},
        )
        assert resp.status_code == 409
        assert len(client.get(f"{url}/revisions").json()) == 2

    def test_restore_revision(self, client):
        _register(client)
        _login(client)

        nb = client.post("/api/notebooks/", json={"title": "NB"}).json()

        entry = client.post(
            "/api/entries/",
            json={"notebook_id": nb["id"], "title": "E", "content_blocks": [{"type": "text", "text": "v1"}]},
        ).json()
        entry_id = entry["id"]

        # Checkpoint → revision with the current state (v1), then autosave v2
        client.put(f"/api/entries/{entry_id}", json={"checkpoint": True})
        client.put(
            f"/api/entries/{entry_id}",
            json={"content_blocks": [{"type": "text", "text": "v2"}]},
        )

        revisions = client.get(f"/api/entries/{entry_id}/revisions").json()
        assert len(revisions) == 1
        rev_id = revisions[0]["id"]

        # Restore revision (v1)
        resp = client.post(f"/api/entries/{entry_id}/revisions/{rev_id}/restore")
        assert resp.status_code == 200
        assert resp.json()["content_blocks"] == [{"type": "text", "text": "v1"}]
        assert resp.json()["version"] == 3

        # Should have created an undo checkpoint, tagged before_restore.
        revisions = client.get(f"/api/entries/{entry_id}/revisions").json()
        assert len(revisions) == 2
        kinds = {r["kind"] for r in revisions}
        assert kinds == {"manual", "before_restore"}


class TestAttachments:
    def _entry(self, client):
        _register(client)
        nb = client.post("/api/notebooks/", json={"title": "NB"}).json()
        return client.post(
            "/api/entries/",
            json={"notebook_id": nb["id"], "title": "E", "content_blocks": [], "tags": []},
        ).json()["id"]

    def _upload(self, client, entry_id, filename, content, **data):
        return client.post(
            "/api/attachments/",
            data={"entry_id": entry_id, **data},
            files={"file": (filename, content, "image/png")},
        )

    def test_same_name_uploads_do_not_overwrite(self, client):
        entry_id = self._entry(client)
        a = self._upload(client, entry_id, "image.png", b"first").json()
        b = self._upload(client, entry_id, "image.png", b"second").json()
        c = self._upload(client, entry_id, "image.png", b"third").json()

        names = [a["filename"], b["filename"], c["filename"]]
        assert names == ["image.png", "image-2.png", "image-3.png"]
        assert client.get(f"/api/attachments/{a['id']}").content == b"first"
        assert client.get(f"/api/attachments/{b['id']}").content == b"second"
        assert client.get(f"/api/attachments/{c['id']}").content == b"third"

    def test_rename_onto_existing_name_conflicts(self, client):
        entry_id = self._entry(client)
        a = self._upload(client, entry_id, "a.png", b"A").json()
        b = self._upload(client, entry_id, "b.png", b"B").json()

        resp = client.patch(f"/api/attachments/{b['id']}", json={"filename": "a.png"})
        assert resp.status_code == 409
        assert client.get(f"/api/attachments/{a['id']}").content == b"A"
        assert client.get(f"/api/attachments/{b['id']}").content == b"B"

        # Renaming to the same name, or a free one, still works
        resp = client.patch(f"/api/attachments/{b['id']}", json={"filename": "b.png"})
        assert resp.status_code == 200
        resp = client.patch(f"/api/attachments/{b['id']}", json={"filename": "c.png"})
        assert resp.status_code == 200 and resp.json()["filename"] == "c.png"

    def test_replace_updates_existing_attachment_in_place(self, client):
        entry_id = self._entry(client)
        a = self._upload(client, entry_id, "spectrum.csv", b"old").json()
        b = self._upload(client, entry_id, "spectrum.csv", b"newer", on_conflict="replace").json()

        assert b["id"] == a["id"] and b["filename"] == "spectrum.csv" and b["size"] == 5
        assert len(client.get(f"/api/attachments/entry/{entry_id}").json()) == 1
        assert client.get(f"/api/attachments/{a['id']}").content == b"newer"

        # Replace with no existing match just creates it
        c = self._upload(client, entry_id, "other.csv", b"x", on_conflict="replace").json()
        assert c["filename"] == "other.csv" and c["id"] != a["id"]
