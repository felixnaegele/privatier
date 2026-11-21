"""Walks through the real Mac window with made-up data, with the engine working in the background as in the app.

    .venv/bin/python tools/native_live_test.py [folder for pictures]

A window opens on screen for about a minute and closes by itself. It adds a copy of sample_project, answers an
issue, keeps a value, runs a spot check, makes a copy with a key and restores it. Prints verdicts only.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import AppKit  # noqa: E402
from Foundation import NSTimer  # noqa: E402
from PyObjCTools import AppHelper  # noqa: E402

from privatier.app import native  # noqa: E402
from privatier.app.projects import ProjectStore  # noqa: E402
from privatier.app.service import AppSession  # noqa: E402

PASSWORD = "a long password"
results: list[tuple[str, bool]] = []


def check(label: str, good) -> None:
    results.append((label, bool(good)))
    print(f"[{'ok' if good else 'FAIL'}] {label}", flush=True)


def snap(view, path: Path | None) -> None:
    if path is None or view is None:
        return
    rep = view.bitmapImageRepForCachingDisplayInRect_(view.bounds())
    view.cacheDisplayInRect_toBitmapImageRep_(view.bounds(), rep)
    path.write_bytes(bytes(rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, None)))


def main() -> None:
    pictures = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if pictures:
        pictures.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp())
    work = tmp / "Studie"
    shutil.copytree(ROOT / "sample_project", work, ignore=shutil.ignore_patterns("Privatier"))
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)
    c = native.Controller(AppSession(ProjectStore(tmp / "settings" / "projects.json")))
    delegate = native.AppDelegate.alloc().init()
    delegate.c = c
    app.setDelegate_(delegate)
    app.setMainMenu_(native._menu(delegate))
    app.finishLaunching()
    app.activateIgnoringOtherApps_(True)

    def idle() -> bool:
        return not c.busy and not c.working and not c.adding and not c.locked and not c.timers and c.worker.jobs.empty()

    def pic(name):
        return pictures / f"{name}.png" if pictures else None

    state: dict = {}

    def s_start():
        c.start()
        check("window opened", c.window.isVisible())
        c.add_project([str(work)])

    def s_opened():
        check("project read in the background", c.scan is not None and len(c.scan["files"]) > 3)
        check("protection sheet came up after reading", c.sheet == "setup" and c.window.attachedSheet() is not None)
        snap(c.setup.contentView(), pic("live_protection"))
        c.setup_stage("points")
        snap(c.setup.contentView(), pic("live_issues"))
        c.close_sheet()

    def s_closed():
        check("sheet closed", c.sheet is None and c.window.attachedSheet() is None)
        q = next(iter(c.points.values()), None)
        state["q"] = q
        state["open_before"] = c.unanswered()
        if q:
            c.open_popover(c.status_button, [q["id"]])

    def s_popover():
        q = state["q"]
        if q:
            check("issue window opened", c.popover.isShown())
            snap(c.pop_box, pic("live_popover"))
            c.set_answer(q, q["options"][0]["value"])

    def s_answered():
        if state["q"]:
            check("answer counted", c.unanswered() == state["open_before"] - 1)
            c.close_popover()
        keepable = next((f for f in c.scan["findings"] if f["can_keep"]), None)
        state["kept"] = keepable["id"] if keepable else None
        if keepable:
            c.ui().keep.add(keepable["id"])
            c.keep_changed()

    def s_kept():
        if state["kept"]:
            f = next((f for f in c.scan["findings"] if f["id"] == state["kept"]), None)
            check("value kept as written after the engine read again", f is not None and f["kept"])
        c.term.setStringValue_("Kontrolle")
        c.add_term()

    def s_spot():
        check("spot check found the word and replaced it", "Kontrolle" in c.ui().extra and not c.spot_result.isHidden())
        snap(c.window.contentView(), pic("live_main"))
        c.open_copy()

    def s_copy_form():
        check("copy sheet came up", c.sheet == "copy" and c.window.attachedSheet() is not None)
        c.password.setStringValue_(PASSWORD)
        c.password2.setStringValue_(PASSWORD)
        c.copy_go()

    def s_copied():
        check("copy written", bool(c.output) and Path(c.output).is_dir())
        check("key kept inside the project", (work / "Privatier").is_dir() and c.scan["has_key"])
        snap(c.copy_sheet.contentView(), pic("live_copy_done"))
        c.close_sheet()
        c.set_mode("restore")

    def s_restore():
        check("restore view shown", not c.restore_view.isHidden() and c.restore_at == "form")
        c.set_restore_paths([c.output])
        c.restore_password.setStringValue_(PASSWORD)
        c.restore_go()

    def s_restored():
        out = c.restore.get("output")
        check("results restored", bool(out) and Path(out).is_dir())
        snap(c.window.contentView(), pic("live_restored"))
        c.set_mode("copy")
        check("back to Make a copy", c.mode == "copy" and not c.panes.isHidden())

    steps = [s_start, s_opened, s_closed, s_popover, s_answered, s_kept, s_spot, s_copy_form, s_copied, s_restore,
             s_restored]
    at = {"i": 0, "wait": 0}

    def tick(timer):
        at["wait"] += 1
        if at["i"] and not idle() and at["wait"] < 600:
            return
        if at["i"] >= len(steps):
            timer.invalidate()
            finish()
            return
        at["wait"] = 0
        try:
            steps[at["i"]]()
        except Exception as exc:
            check(f"step {steps[at['i']].__name__} ran ({type(exc).__name__})", False)
        at["i"] += 1

    def finish():
        passed = all(good for _, good in results)
        print("LIVE WINDOW TEST PASSED" if passed else "LIVE WINDOW TEST FAILED", flush=True)
        shutil.rmtree(tmp, ignore_errors=True)
        AppHelper.stopEventLoop()

    NSTimer.scheduledTimerWithTimeInterval_repeats_block_(0.4, True, tick)
    AppHelper.runEventLoop()


if __name__ == "__main__":
    main()
