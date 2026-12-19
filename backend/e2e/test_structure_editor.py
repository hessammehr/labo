import json
from pathlib import Path

from playwright.sync_api import expect


KET = json.dumps(
    {
        "root": {"nodes": [{"$ref": "mol0"}]},
        "mol0": {
            "type": "molecule",
            "atoms": [{"label": "O", "location": [0, 0, 0]}, {"label": "C", "location": [1, 0, 0]}],
            "bonds": [{"type": 1, "atoms": [0, 1]}],
        },
    }
)


def test_open_edit_and_reopen_a_legacy_structure(lab):
    lab.put(lab.entry_id, content_blocks=[{"type": "chemStructure", "props": {"ket": KET}}])
    page = lab.open()
    block = page.locator("[data-file-block]").filter(has_text="Loading…")
    block.click()
    modal = page.get_by_role("dialog", name="Edit chemical structure")
    canvas = modal.get_by_role("application", name="Chemical structure editor")
    expect(canvas.locator("text").filter(has_text="O").first).to_be_attached()
    canvas.focus()
    canvas.press("6")
    canvas.click(position={"x": 75, "y": 75})
    with page.expect_response(
        lambda response: (
            response.request.method == "PUT"
            and response.url.endswith(f"/api/entries/{lab.entry_id}")
        ),
    ) as saved:
        modal.get_by_role("button", name="Save to entry").click()
    assert saved.value.ok
    expect(page.get_by_role("img", name="Chemical structure")).to_be_visible()
    block_props = lab.entry()["content_blocks"][0]["props"]
    assert ":O" in block_props["drawing"]
    assert len(block_props["drawing"]) > 600
    assert '<metadata id="molsketch">' in block_props["svgPreview"]
    page = lab.open()
    page.get_by_role("img", name="Chemical structure").click()
    canvas = page.get_by_role("application", name="Chemical structure editor")
    expect(canvas).to_be_visible()
    expect(canvas.locator("[data-bond]")).to_have_count(7)


def _draw_structure_draft(lab):
    lab.put(
        lab.entry_id,
        content_blocks=[
            {
                "id": "draft-structure",
                "type": "chemStructure",
                "props": {"ket": KET},
            }
        ],
    )
    page = lab.open()
    page.locator("[data-file-block]").filter(has_text="Loading…").click()
    modal = page.get_by_role("dialog", name="Edit chemical structure")
    canvas = modal.get_by_role("application", name="Chemical structure editor")
    expect(canvas.locator("[data-bond]")).to_have_count(1)
    modal.get_by_role("button", name="Benzene", exact=True).click()
    canvas.click(position={"x": 225, "y": 165})
    expect(canvas.locator("[data-bond]")).to_have_count(7)
    assert lab.entry()["content_blocks"][0]["props"] == {"ket": KET}
    return page, modal, canvas


def test_structure_draft_survives_refresh_in_the_same_tab(lab):
    page, modal, canvas = _draw_structure_draft(lab)
    second_tab = lab.open()
    second_tab.locator("[data-file-block]").filter(has_text="Loading…").click()
    expect(second_tab.get_by_role("application").locator("[data-bond]")).to_have_count(1)
    second_tab.close()

    page.reload()
    page.locator("[data-file-block]").filter(has_text="Loading…").click()
    expect(canvas.locator("[data-bond]")).to_have_count(7)
    expect(modal.get_by_text("Recovered drawing draft", exact=True)).to_be_visible()
    assert lab.entry()["content_blocks"][0]["props"] == {"ket": KET}

    with page.expect_response(
        lambda response: (
            response.request.method == "PUT"
            and response.url.endswith(f"/api/entries/{lab.entry_id}")
        ),
    ) as saved:
        modal.get_by_role("button", name="Save to entry").click()
    assert saved.value.ok
    page.reload()
    page.get_by_role("img", name="Chemical structure").click()
    expect(canvas.locator("[data-bond]")).to_have_count(7)
    expect(modal.get_by_text("Recovered drawing draft", exact=True)).to_have_count(0)


def test_structure_draft_cannot_replace_a_newer_saved_drawing(lab):
    page, modal, canvas = _draw_structure_draft(lab)
    newer = json.loads(KET)
    newer["mol0"]["atoms"][0]["label"] = "N"
    props = {"ket": json.dumps(newer)}
    lab.put(
        lab.entry_id,
        content_blocks=[
            {
                "id": "draft-structure",
                "type": "chemStructure",
                "props": props,
            }
        ],
    )
    page.reload()
    block = page.locator("[data-file-block]").filter(has_text="Loading…")
    block.click()
    expect(canvas.locator("[data-bond]")).to_have_count(7)
    expect(modal.get_by_text("The saved drawing changed.", exact=False)).to_be_visible()
    expect(modal.get_by_role("button", name="Save to entry")).to_be_disabled()
    tools = modal.get_by_role("navigation", name="Drawing tools")
    tools.get_by_label("File", exact=True).click()
    tools.get_by_label("Save", exact=True).hover()
    with page.expect_download() as exported:
        tools.get_by_role("button", name="Save editable drawing", exact=True).click()
    assert exported.value.suggested_filename.endswith(".molsketch")
    assert Path(exported.value.path()).stat().st_size > 0

    modal.get_by_role("button", name="Discard draft").click()
    block.click()
    expect(canvas.locator("[data-bond]")).to_have_count(1)
    expect(canvas.locator("text").filter(has_text="N").first).to_be_attached()
    expect(modal.get_by_role("button", name="Save to entry")).to_be_enabled()
    assert lab.entry()["content_blocks"][0]["props"] == props


def test_structure_draft_survives_a_failed_entry_save(lab):
    page, modal, canvas = _draw_structure_draft(lab)
    page.on("dialog", lambda dialog: dialog.accept())
    modal.get_by_role("button", name="Save to entry").click()
    key = f"labo:draft:{lab.entry_id}"
    draft = page.evaluate("key => JSON.parse(localStorage.getItem(key))", key)
    assert draft["content_blocks"][0]["props"]["drawing"]
    # Make the final save conflict with another session, so only the draft remains.
    lab.put(lab.entry_id, title="Renamed elsewhere")
    page.reload()
    assert lab.entry()["content_blocks"][0]["props"] == {"ket": KET}
    expect(page.get_by_text("were found in this browser")).to_be_visible()
    page.get_by_role("button", name="Restore", exact=True).click()
    page.get_by_role("img", name="Chemical structure").click()
    expect(canvas.locator("[data-bond]")).to_have_count(7)


def test_create_reopen_and_edit_native_structure(lab):
    lab.put(lab.entry_id, content_blocks=[{"type": "chemStructure", "props": {}}])
    page = lab.open()
    page.get_by_text("Click to draw a structure", exact=True).click()
    modal = page.get_by_role("dialog", name="Edit chemical structure")
    bonds = modal.get_by_role("application").locator("[data-bond]")
    for count, x in [(6, 150), (12, 100)]:
        modal.get_by_role("button", name="Benzene", exact=True).click()
        modal.get_by_role("application").click(position={"x": x, "y": 150})
        expect(bonds).to_have_count(count)
        with page.expect_response(
            lambda r: r.request.method == "PUT" and r.url.endswith(f"/api/entries/{lab.entry_id}")
        ) as saved:
            modal.get_by_role("button", name="Save to entry").click()
        assert saved.value.ok
        props = lab.entry()["content_blocks"][0]["props"]
        assert props["drawing"] and props["svgPreview"] and props["url"]
        page.reload()
        page.get_by_role("img", name="Chemical structure").click()
        expect(bonds).to_have_count(count)
        assert lab.entry()["content_blocks"][0]["props"] == props


def test_open_a_snapshot_with_only_an_editable_svg(lab):
    page, modal, canvas = _draw_structure_draft(lab)
    with page.expect_response(
        lambda r: r.request.method == "PUT" and r.url.endswith(f"/api/entries/{lab.entry_id}")
    ):
        modal.get_by_role("button", name="Save to entry").click()
    props = {"svgPreview": lab.entry()["content_blocks"][0]["props"]["svgPreview"]}
    lab.put(lab.entry_id, content_blocks=[{"type": "chemStructure", "props": props}])
    page.reload()
    page.get_by_role("img", name="Chemical structure").click()
    expect(canvas.locator("[data-bond]")).to_have_count(7)
    modal.get_by_role("button", name="Cancel", exact=True).click()
    assert lab.entry()["content_blocks"][0]["props"] == props


def test_unreadable_drawing_cannot_be_overwritten_by_an_empty_canvas(lab):
    props = {"drawing": "truncated", "svgPreview": '<svg xmlns="http://www.w3.org/2000/svg"/>'}
    lab.put(lab.entry_id, content_blocks=[{"type": "chemStructure", "props": props}])
    page = lab.open()
    page.get_by_role("img", name="Chemical structure").click()
    modal = page.get_by_role("dialog", name="Edit chemical structure")
    expect(modal.get_by_role("alert")).to_contain_text("could not be opened")
    expect(modal.get_by_role("button", name="Save to entry")).to_be_disabled()
    assert lab.entry()["content_blocks"][0]["props"] == props
