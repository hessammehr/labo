import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import app

engine = create_engine(
    "sqlite:///file:test_att?mode=memory&cache=shared&uri=true",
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


def _setup(client) -> str:
    """Register, login, create a notebook + entry. Return the entry id."""
    client.post("/api/auth/register", json={"name": "A", "email": "a@a.com", "password": "secret123"})
    client.post("/api/auth/login", json={"email": "a@a.com", "password": "secret123"})
    nb = client.post("/api/notebooks/", json={"title": "nb", "description": ""}).json()
    entry = client.post(
        "/api/entries/",
        json={"notebook_id": nb["id"], "title": "e", "content_blocks": [], "tags": []},
    ).json()
    return entry["id"]


def _upload(client, entry_id: str, filename: str, content: bytes = b"x", content_type: str | None = None):
    """Upload an attachment, optionally overriding content_type."""
    ct = content_type or "application/octet-stream"
    return client.post(
        "/api/attachments/",
        data={"entry_id": entry_id},
        files={"file": (filename, content, ct)},
    )


class TestMimeDetection:
    """The backend should infer a useful MIME type from the filename
    when the client sends application/octet-stream."""

    @pytest.mark.parametrize(
        "filename, expected_mime",
        [
            ("data.json", "application/json"),
            ("notes.md", "text/markdown"),
            ("style.css", "text/css"),
            ("data.csv", "text/csv"),
            ("page.html", "text/html"),
            ("script.py", "text/x-python"),
        ],
    )
    def test_mime_guessed_from_extension(self, client, filename, expected_mime):
        entry_id = _setup(client)
        resp = _upload(client, entry_id, filename)
        assert resp.status_code == 201
        assert resp.json()["mime_type"] == expected_mime

    def test_browser_mime_preserved_when_informative(self, client):
        entry_id = _setup(client)
        resp = _upload(client, entry_id, "file.bin", content_type="image/png")
        assert resp.status_code == 201
        assert resp.json()["mime_type"] == "image/png"

    def test_octet_stream_kept_when_extension_unknown(self, client):
        entry_id = _setup(client)
        resp = _upload(client, entry_id, "data.xyzzy")
        assert resp.status_code == 201
        assert resp.json()["mime_type"] == "application/octet-stream"


class TestFilenameSafety:
    """Client-supplied names must never escape the entry's storage directory."""

    def test_upload_strips_directory_components(self, client):
        from pathlib import Path

        from app.core.config import settings

        entry_id = _setup(client)
        for name in ["../../evil.txt", "..\\..\\evil.txt", "C:\\Users\\me\\evil.txt"]:
            resp = _upload(client, entry_id, name, b"x")
            assert resp.status_code == 201
            assert "/" not in resp.json()["filename"] and "\\" not in resp.json()["filename"]
        entry_dir = settings.storage_dir / entry_id
        stored = {p.name for p in entry_dir.iterdir()}
        assert stored == {"evil.txt", "evil-2.txt", "evil-3.txt"}
        assert not (Path(settings.storage_dir).parent / "evil.txt").exists()

    def test_upload_with_only_dots_gets_default_name(self, client):
        entry_id = _setup(client)
        assert _upload(client, entry_id, "..").json()["filename"] == "unnamed"

    @pytest.mark.parametrize("bad", ["../x.txt", "sub/x.txt", "..", "", "  "])
    def test_rename_rejects_path_like_names(self, client, bad):
        entry_id = _setup(client)
        att = _upload(client, entry_id, "a.txt").json()
        resp = client.patch(f"/api/attachments/{att['id']}", json={"filename": bad})
        assert resp.status_code == 400
        assert client.get(f"/api/attachments/{att['id']}").content == b"x"

    def test_files_api_put_rejects_traversal(self, client):
        entry_id = _setup(client)
        token = client.post(
            "/api/scoped-tokens/",
            json={
                "resource_type": "entry",
                "resource_id": entry_id,
                "access_level": "readwrite",
                "label": "t",
            },
        ).json()["token"]
        auth = {"Authorization": f"Bearer {token}"}
        for bad in ["sub/x.txt", "..%2Fx.txt", "%2E%2E%2F%2E%2E%2Fx.txt"]:
            assert client.put(f"/api/v1/files/{bad}", content=b"x", headers=auth).status_code == 400
        assert client.put("/api/v1/files/ok.txt", content=b"x", headers=auth).status_code == 201


class TestFilenameHelpers:
    @pytest.mark.parametrize(
        "raw, expected",
        [
            ("image.png", "image.png"),
            ("../../etc/passwd", "passwd"),  # zip-slip style archive member
            ("a\\b\\c.txt", "c.txt"),
            ("dir/", "unnamed"),
            ("..", "unnamed"),
            (None, "unnamed"),
            ("  spaced.txt ", "spaced.txt"),
        ],
    )
    def test_basename(self, raw, expected):
        from app.core.filenames import basename

        assert basename(raw) == expected

    def test_checked_filename(self):
        from fastapi import HTTPException

        from app.core.filenames import checked_filename

        assert checked_filename(" ok.txt ") == "ok.txt"
        for bad in ["", ".", "..", "a/b", "a\\b", "a\0b"]:
            with pytest.raises(HTTPException):
                checked_filename(bad)
