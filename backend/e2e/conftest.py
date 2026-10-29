"""Browser end-to-end tests against a throwaway Labo server.

Run with:  make test-e2e
(one-time:  cd backend && uv run --extra e2e playwright install chromium)

Each session starts its own uvicorn on a free port with LABO_DATA_DIR pointed
at a temporary directory, serving the built frontend (frontend/dist). The
environment variable overrides backend/.env, so the real data dir is never
touched — this is asserted before any test runs.

If Chromium fails to start with a missing shared library (e.g. libasound.so.2)
and you can't install it system-wide, extract the .deb somewhere and point
LD_LIBRARY_PATH at it; the variable is passed through to the browser.
"""

import os
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import Browser, BrowserContext, Page, sync_playwright

BACKEND_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIST = BACKEND_DIR.parent / "frontend" / "dist"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def base_url():
    if not (FRONTEND_DIST / "index.html").is_file():
        pytest.exit("frontend/dist missing — run `make build-frontend` first", returncode=2)

    data_dir = Path(tempfile.mkdtemp(prefix="labo-e2e-"))
    port = _free_port()
    env = {**os.environ, "LABO_DATA_DIR": str(data_dir)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port),
         "--timeout-graceful-shutdown", "1"],
        cwd=BACKEND_DIR,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                if httpx.get(f"{url}/health", timeout=0.5).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        else:
            pytest.exit("e2e server did not start", returncode=2)
        # Safety: the server must be using the throwaway data dir.
        assert (data_dir / "labo.db").exists(), "e2e server is not using the temp data dir"
        yield url
    finally:
        proc.terminate()
        proc.wait(timeout=10)


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


# Records whether the red "Changes not saved" banner ever appeared, so tests
# can assert it doesn't even flash.
_WATCH_SAVE_ERROR = """
window.__sawSaveError = false;
new MutationObserver(() => {
  if (document.body && document.body.innerText.includes("Changes not saved")) window.__sawSaveError = true;
}).observe(document, { subtree: true, childList: true, characterData: true });
"""


class Lab:
    """A logged-in user with one notebook and one (initially empty) entry."""

    def __init__(self, base_url: str, context: BrowserContext):
        self.base_url = base_url
        self.context = context
        self.context.add_init_script(_WATCH_SAVE_ERROR)
        api = context.request
        email = f"{uuid.uuid4().hex[:10]}@example.com"
        assert api.post(
            f"{base_url}/api/auth/register",
            data={"name": "E2E", "email": email, "password": "secret123"},
        ).ok
        self.notebook_id = api.post(f"{base_url}/api/notebooks/", data={"title": "NB"}).json()["id"]
        self.entry_id = self.create_entry("Entry")

    def create_entry(self, title: str, text: str | None = None) -> str:
        blocks = [paragraph(text)] if text else []
        return self.context.request.post(
            f"{self.base_url}/api/entries/",
            data={"notebook_id": self.notebook_id, "title": title, "content_blocks": blocks},
        ).json()["id"]

    def put(self, entry_id: str, **body) -> dict:
        return self.context.request.put(f"{self.base_url}/api/entries/{entry_id}", data=body).json()

    def open(self) -> Page:
        page = self.context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(self.base_url + "/")
        try:
            page.locator(".bn-editor").first.wait_for(timeout=10_000)
        except Exception as exc:
            raise AssertionError(
                f"editor did not load; page errors: {errors}; page text: {page.locator('body').inner_text()[:400]!r}"
            ) from exc
        page.wait_for_timeout(500)  # let the editor settle its initial snapshot
        return page

    def entry(self) -> dict:
        return self.context.request.get(f"{self.base_url}/api/entries/{self.entry_id}").json()

    def entry_text(self) -> str:
        return blocks_text(self.entry()["content_blocks"])

    def revisions(self, entry_id: str | None = None) -> list[dict]:
        eid = entry_id or self.entry_id
        return self.context.request.get(f"{self.base_url}/api/entries/{eid}/revisions").json()


def paragraph(text: str) -> dict:
    return {"type": "paragraph", "content": [{"type": "text", "text": text, "styles": {}}]}


def blocks_text(blocks) -> str:
    out = []
    for b in blocks or []:
        for c in b.get("content") or []:
            if isinstance(c, dict):
                out.append(c.get("text", ""))
        out.append(blocks_text(b.get("children")))
    return " ".join(t for t in out if t)


def type_in(page: Page, text: str) -> None:
    page.locator(".bn-editor").first.click()
    page.keyboard.press("Control+End")
    page.keyboard.type(text)


def editor_text(page: Page) -> str:
    return page.locator(".bn-editor").first.inner_text()


@pytest.fixture
def lab(base_url: str, browser: Browser):
    context = browser.new_context()
    yield Lab(base_url, context)
    context.close()
