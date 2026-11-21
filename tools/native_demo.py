"""Pictures of the Mac window, drawn off-screen with made-up data, to look at every screen without clicking.

    .venv/bin/python tools/native_demo.py <output folder>

It copies sample_project (made-up data, see tools/make_sample_data.py) to a temporary folder, opens it in the real
window code, goes through the main steps and saves one PNG per step. Nothing is shown on screen. Use only made-up
data here: the pictures show the values.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import AppKit  # noqa: E402

from privatier.app import native  # noqa: E402
from privatier.app.projects import ProjectStore  # noqa: E402
from privatier.app.service import AppSession  # noqa: E402


def snap(view, path: Path) -> None:
    view.layoutSubtreeIfNeeded()
    view.displayIfNeeded()
    rep = view.bitmapImageRepForCachingDisplayInRect_(view.bounds())
    view.cacheDisplayInRect_toBitmapImageRep_(view.bounds(), rep)
    path.write_bytes(bytes(rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, None)))
    print("wrote", path.name)


def window(c, out: Path, name: str) -> None:
    frame = c.window.contentView().superview()  # with the toolbar
    snap(frame if frame is not None else c.window.contentView(), out / f"{name}.png")


def sheet(c, which, out: Path, name: str) -> None:
    snap(which.contentView(), out / f"{name}.png")


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "native_demo")
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp())
    work = tmp / "Studie"
    shutil.copytree(ROOT / "sample_project", work, ignore=shutil.ignore_patterns("Privatier"))
    AppKit.NSApplication.sharedApplication()
    session = AppSession(ProjectStore(tmp / "settings" / "projects.json"))
    c = native.Controller(session, sync=True)
    c.window.setFrame_display_(AppKit.NSMakeRect(0, 0, 1040, 760), False)
    c.start()
    window(c, out, "01_empty")
    c.add_project([str(work)])
    sheet(c, c.setup, out, "02_protection")
    c.setup_stage("points")
    sheet(c, c.setup, out, "03_issues")
    c.close_sheet()
    window(c, out, "04_all_files")
    for it in c.top_items:  # open every file and its first rows, as a user would
        c.ui().open_rows.add("f|" + it.file["path"])
        for node in c.nodes_of(it.file["path"])[:3]:
            if "key" in node:
                c.ui().open_rows.add(node["key"])
    c.render_outline(False)
    window(c, out, "05_opened")
    table = next((f for f in c.scan["files"] if f["kind"] == "table"), None)
    if table:
        c.ui().file = table["path"]
        c.render_files()
        c.render_outline(False)
        window(c, out, "06_one_table")
    c.ui().file = None
    c.render_files()
    c.render_outline(False)
    c.term.setStringValue_("Quetzalcoatl")
    c.add_term()
    window(c, out, "07_spot_nowhere")
    c.term.setStringValue_("Kontrolle")
    c.add_term()
    window(c, out, "08_spot_found")
    c.open_copy()
    sheet(c, c.copy_sheet, out, "09_copy_form")
    c.password.setStringValue_("a long password")
    c.password2.setStringValue_("a long password")
    c.copy_go()
    sheet(c, c.copy_sheet, out, "10_copy_done")
    c.close_sheet()
    c.set_mode("restore")
    window(c, out, "11_restore_form")
    c.set_restore_paths([c.output])
    c.restore_password.setStringValue_("a long password")
    c.restore_go()
    window(c, out, "12_restored")
    c.set_mode("copy")
    c.open_setup("protection")
    c.set_level(4)
    sheet(c, c.setup, out, "13_level4")
    c.open_info(4)  # what the "i" of level 4 shows
    snap(c.info_doc, out / "13_level4_info.png")
    c.open_info(1)
    snap(c.info_doc, out / "13_level1_info.png")
    c.close_sheet()
    c.window.setFrame_display_(AppKit.NSMakeRect(0, 0, 860, 600), False)
    window(c, out, "14_smallest")
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
