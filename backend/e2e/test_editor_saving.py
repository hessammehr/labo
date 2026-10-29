"""Unsaved edits must never be lost silently.

Covers the failure modes behind the lost "Group meetings" notes: rejected
saves, offline/failed saves, closing the tab, and two editors diverging.
"""

import re
import time

from conftest import blocks_text, editor_text, paragraph, type_in
from playwright.sync_api import Page, expect

SAVE_ERROR = "Changes not saved"
CONFLICT = "changed elsewhere"
DRAFT_FOUND = "were found in this browser"


def wait_saved(lab, text: str, timeout_s: float = 10) -> None:
    # Poll the API rather than the UI: the server is the source of truth.
    end = time.time() + timeout_s
    while time.time() < end:
        if text in lab.entry_text():
            return
        time.sleep(0.2)
    raise AssertionError(f"{text!r} never reached the server; has {lab.entry_text()!r}")


# --- leaving the page ---------------------------------------------------


def test_closing_tab_with_unsaved_changes_prompts(lab):
    page = lab.open()
    dialogs = []
    page.on("dialog", lambda d: (dialogs.append(d.type), d.dismiss()))
    type_in(page, "unsaved")
    page.close(run_before_unload=True)
    page.wait_for_timeout(500)
    assert dialogs == ["beforeunload"]


def test_leaving_immediately_keeps_draft_and_offers_restore(lab):
    page = lab.open()
    page.on("dialog", lambda d: d.accept())  # user insists on leaving
    type_in(page, "left-immediately")
    # Normally the tab-close seal saves the content. Make it fail: another
    # session edits the entry first, so the final save is rejected (409) and
    # only the local draft is left. (Offline emulation doesn't cover
    # keepalive requests, so it can't be used here.)
    lab.put(lab.entry_id, content_blocks=[paragraph("other-session")])
    page.goto("about:blank")  # well before autosave (2 s) and draft debounce
    page.wait_for_timeout(500)
    assert lab.entry_text() == "other-session"

    page2 = lab.open()
    expect(page2.get_by_text(DRAFT_FOUND)).to_be_visible()
    page2.get_by_role("button", name="Restore", exact=True).click()
    wait_saved(lab, "left-immediately")
    expect(page2.get_by_text(DRAFT_FOUND)).to_have_count(0)


# --- failed saves -------------------------------------------------------


def test_offline_shows_banner_and_saves_on_reconnect(lab):
    page = lab.open()
    lab.context.set_offline(True)
    type_in(page, "typed-offline")
    expect(page.get_by_text(SAVE_ERROR)).to_be_visible(timeout=10_000)
    # A revision can still be requested (previously the button stayed disabled).
    expect(page.get_by_title("Create revision")).to_be_enabled()

    lab.context.set_offline(False)
    wait_saved(lab, "typed-offline")
    expect(page.get_by_text(SAVE_ERROR)).to_have_count(0)


def test_server_error_shows_banner_and_retry_saves(lab):
    page = lab.open()
    put = re.compile(r".*/api/entries/[0-9a-f]+$")
    page.route(put, lambda r: r.fulfill(status=500, body="boom") if r.request.method == "PUT" else r.continue_())
    type_in(page, "server-down")
    expect(page.get_by_text(SAVE_ERROR)).to_be_visible(timeout=10_000)
    assert lab.entry_text() == ""

    page.unroute(put)
    page.get_by_role("button", name="Retry").click()
    wait_saved(lab, "server-down")
    expect(page.get_by_text(SAVE_ERROR)).to_have_count(0)


# --- two editors diverging ----------------------------------------------


def _diverge(lab) -> tuple[Page, Page, str, str]:
    """Edit the same entry in two tabs; return (winner, loser, w_text, l_text)."""
    t1, t2 = lab.open(), lab.open()
    type_in(t1, "from-tab-one")
    type_in(t2, "from-tab-two")
    banner1, banner2 = t1.get_by_text(CONFLICT), t2.get_by_text(CONFLICT)
    end = time.time() + 10
    while not (banner1.count() or banner2.count()):
        assert time.time() < end, "neither tab showed the conflict banner"
        time.sleep(0.2)
    assert not (banner1.count() and banner2.count()), "both tabs think they lost"
    if banner2.count():
        winner, loser, w, l = t1, t2, "from-tab-one", "from-tab-two"
    else:
        winner, loser, w, l = t2, t1, "from-tab-two", "from-tab-one"
    # Exactly one tab wins; the loser keeps its text and isn't overwritten.
    assert lab.entry_text() == w
    assert l in editor_text(loser)
    # A conflict shows only the conflict banner, never (even briefly) the
    # generic save-error one.
    assert loser.evaluate("window.__sawSaveError") is False
    return winner, loser, w, l


def _conflict_revision(lab) -> dict:
    revs = [r for r in lab.revisions() if r["kind"] == "conflict"]
    assert len(revs) == 1
    return revs[0]


def test_conflict_keep_mine_sets_other_version_aside(lab):
    winner, loser, w, l = _diverge(lab)
    loser.get_by_role("button", name="Keep my version").click()

    wait_saved(lab, l)
    expect(loser.get_by_text(CONFLICT)).to_have_count(0)
    rev = _conflict_revision(lab)
    assert blocks_text(rev["content_blocks"]) == w
    # Shared ancestor recorded: the empty entry both tabs started from.
    assert rev["base_version"] == 1
    assert blocks_text(rev["base_content_blocks"]) == ""
    assert rev["base_at"]
    # The other tab had no unsaved changes left, so it follows the server.
    expect(winner.locator(".bn-editor").first).to_contain_text(l)


def test_conflict_use_other_sets_mine_aside_and_is_restorable(lab):
    winner, loser, w, l = _diverge(lab)
    loser.get_by_role("button", name="Use the other version").click()

    expect(loser.get_by_text(CONFLICT)).to_have_count(0)
    expect(loser.locator(".bn-editor").first).to_contain_text(w)
    assert lab.entry_text() == w
    rev = _conflict_revision(lab)
    assert blocks_text(rev["content_blocks"]) == l
    assert rev["base_version"] == 1
    # No stale draft is offered afterwards: both versions are on the server.
    # (Close the tabs first: over plain HTTP/1.1 each tab holds two SSE
    # connections and Chromium allows six per host.)
    winner.close()
    loser.close()
    page = lab.open()
    expect(page.get_by_text(DRAFT_FOUND)).to_have_count(0)

    # Time travel: the set-aside version is in the Revisions pane, previews
    # as itself, and can be restored.
    label = page.get_by_text("Set aside · from v1")
    expect(label).to_be_visible()
    label.click()
    expect(page.get_by_text(l).first).to_be_visible()
    row = page.locator("div.group").filter(has=label)
    row.get_by_title("Restore this revision").click(force=True)
    wait_saved(lab, l)
