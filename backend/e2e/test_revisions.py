"""Revision history: states in time, recorded when an edited entry is left."""

import time

from conftest import blocks_text, paragraph, type_in
from playwright.sync_api import expect


def _wait(predicate, what: str, timeout_s: float = 10) -> None:
    end = time.time() + timeout_s
    while not predicate():
        assert time.time() < end, what
        time.sleep(0.2)


def test_revision_preview_matches_restore(lab):
    eid = lab.entry_id
    lab.put(eid, content_blocks=[paragraph("alpha")], checkpoint=True)
    lab.put(eid, content_blocks=[paragraph("beta")], checkpoint=True)
    lab.put(eid, content_blocks=[paragraph("gamma")])  # current, not a revision
    page = lab.open()

    rows = page.locator("div.group").filter(has=page.get_by_title("Restore this revision"))
    expect(rows).to_have_count(2)  # newest first: beta, alpha
    rows.nth(1).click()
    expect(page.get_by_text("Back to current")).to_be_visible()
    expect(page.locator(".bn-editor").first).to_contain_text("alpha")

    # Restoring the previewed row gives exactly what was previewed.
    rows.nth(1).get_by_title("Restore this revision").click(force=True)
    _wait(lambda: lab.entry_text() == "alpha", f"restore gave {lab.entry_text()!r}")


def test_leaving_an_edited_entry_records_a_revision(lab):
    other = lab.create_entry("Other entry", "untouched")
    page = lab.open()  # opens "Entry" (first)
    type_in(page, "session-one")
    _wait(lambda: "session-one" in lab.entry_text(), "autosave never landed")
    assert lab.revisions() == []

    page.get_by_text("Other entry").click()
    _wait(lambda: len(lab.revisions()) == 1, "no revision recorded on leaving")
    assert blocks_text(lab.revisions()[0]["content_blocks"]) == "session-one"

    # Merely viewing an entry records nothing.
    page.get_by_text("Entry", exact=True).click()
    page.wait_for_timeout(1000)
    assert lab.revisions(other) == []


def test_closing_the_tab_records_unsaved_changes_as_a_revision(lab):
    page = lab.open()
    page.on("dialog", lambda d: d.accept())
    type_in(page, "closed-before-autosave")
    page.goto("about:blank")  # pagehide → keepalive seal with the unsaved content
    _wait(lambda: lab.entry_text() == "closed-before-autosave", "unsaved content not sealed")
    assert [blocks_text(r["content_blocks"]) for r in lab.revisions()] == ["closed-before-autosave"]


def test_reopens_the_last_open_entry(lab):
    lab.create_entry("Second entry", "second")
    page = lab.open()
    page.get_by_text("Second entry").click()
    expect(page.locator(".bn-editor").first).to_contain_text("second")
    page.close()

    page = lab.open()
    expect(page.get_by_placeholder("Entry title")).to_have_value("Second entry")
