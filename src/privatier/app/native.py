"""The Mac window, built from Apple's own controls (AppKit).

There is no web page and no WebKit, so the app needs no network permission: macOS itself keeps it offline.
Everything the window shows comes from AppSession (service.py); this file only draws it and passes on what the user
does. The engine runs on one worker thread, one request at a time, and the window stays responsive meanwhile.

Real values (names, IDs) are shown here and only here: nothing in this file writes them to a file or a log.
"""

from __future__ import annotations

import queue
import threading
from pathlib import Path

import AppKit
import objc
from AppKit import (
    NSAlert, NSApp, NSApplication, NSBox, NSButton, NSColor, NSFont, NSImage, NSImageView, NSMakeRect, NSMenu,
    NSMenuItem, NSOpenPanel, NSOutlineView, NSPanel, NSPopover, NSPopUpButton, NSProgressIndicator, NSScrollView,
    NSSearchField, NSSecureTextField, NSSegmentedControl, NSSplitView, NSStackView, NSSwitch, NSTableColumn,
    NSTableView, NSTextField, NSToolbar, NSToolbarItem, NSView, NSViewController, NSVisualEffectView, NSWindow,
    NSWorkspace,
)
from Foundation import NSURL, NSObject, NSTimer
from PyObjCTools import AppHelper

from .. import __version__
from .service import AppSession, ai_model_ready

FAILED = "Something went wrong. Your original files were not changed."
LIMIT = 200  # values of one column shown at first: the list stays fast with thousands of findings
NO_AI = ("The local AI was not used, so names with no hint around them can be missed. "
         "Look through the copy before you upload it.")
ONLY_HERE = "Add the folder of a project to begin."
UNREACHABLE = "This folder cannot be reached. Add it again."
AI_MISSING = ("Not set up on this computer yet. Without it, names with no hint around them can be missed. "
              "To set it up, run: privatier setup-ai")

V, H = 1, 0  # stack orientations
# One short phrase per protection level, so the choice reads at a glance. The full text is behind the "i".
LEVEL_SHORT = {1: "Codes, reversible with the key", 2: "Dates as month and year, ages exact",
               3: "No key, years only, 10-year age bands", 4: "No key, no dates, outliers blanked"}
SIDE_TEXT = 18  # where text starts in the sidebar: the heading lines up with the icons in the rows
LEADING, TRAILING, CENTER_Y, TOP, CENTER_X = 5, 6, 12, 3, 9  # NSLayoutAttribute
SWITCH, RADIO, TOGGLE = 3, 4, 1  # NSButtonType
MIXED, OFF, ON = -1, 0, 1


# =============================================================================== small building blocks
def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def ref_key(ref) -> tuple:
    return (str(ref[0]), str(ref[1]), int(ref[2])) if ref is not None else None


def looks_like_code(value: str) -> bool:
    import re

    return bool(re.match(r"^[A-Z][A-Z0-9]*_[A-Z0-9_]+$", value or ""))


def symbol(name: str, size: float = 13, color=None, label: str = ""):
    image = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, label or None)
    if image is None:
        return None
    config = AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, 0)
    image = image.imageWithSymbolConfiguration_(config)
    view = NSImageView.imageViewWithImage_(image)
    if color is not None:
        view.setContentTintColor_(color)
    view.setTranslatesAutoresizingMaskIntoConstraints_(False)
    return view


def label(value: str = "", size: float = 13, color=None, bold: bool = False, wrap: bool = False, width: float = 0,
          select: bool = False, mono: bool = False, cut: int = 4, keep: bool = False):
    field = NSTextField.wrappingLabelWithString_(value) if wrap else NSTextField.labelWithString_(value)
    if mono:
        field.setFont_(NSFont.monospacedSystemFontOfSize_weight_(size - 1, 0))
    else:
        field.setFont_(NSFont.systemFontOfSize_weight_(size, AppKit.NSFontWeightSemibold if bold else 0))
    if color is not None:
        field.setTextColor_(color)
    if not wrap:
        field.setLineBreakMode_(cut)
        field.cell().setTruncatesLastVisibleLine_(True)
        field.setContentCompressionResistancePriority_forOrientation_(750 if keep else 250, H)
    if width:
        field.setPreferredMaxLayoutWidth_(width)
        field.widthAnchor().constraintLessThanOrEqualToConstant_(width).setActive_(True)
    field.setSelectable_(select)
    field.setTranslatesAutoresizingMaskIntoConstraints_(False)
    return field


def muted(value: str = "", **kw):
    kw.setdefault("color", NSColor.secondaryLabelColor())
    return label(value, **kw)


def stack(views, orientation=V, spacing: float = 8, align=None, insets=None):
    view = NSStackView.stackViewWithViews_([v for v in views if v is not None])
    view.setOrientation_(orientation)
    view.setSpacing_(spacing)
    view.setAlignment_(align if align is not None else (LEADING if orientation == V else CENTER_Y))
    if insets:
        view.setEdgeInsets_(AppKit.NSEdgeInsets(*insets))
    view.setTranslatesAutoresizingMaskIntoConstraints_(False)
    return view


def pin(child, parent, insets=(0, 0, 0, 0)):
    child.setTranslatesAutoresizingMaskIntoConstraints_(False)
    top, left, bottom, right = insets
    child.topAnchor().constraintEqualToAnchor_constant_(parent.topAnchor(), top).setActive_(True)
    child.leadingAnchor().constraintEqualToAnchor_constant_(parent.leadingAnchor(), left).setActive_(True)
    child.bottomAnchor().constraintEqualToAnchor_constant_(parent.bottomAnchor(), -bottom).setActive_(True)
    child.trailingAnchor().constraintEqualToAnchor_constant_(parent.trailingAnchor(), -right).setActive_(True)


def fixed_width(view, width: float, relation: str = "eq"):
    anchor = view.widthAnchor()
    make = {"eq": anchor.constraintEqualToConstant_, "ge": anchor.constraintGreaterThanOrEqualToConstant_,
            "le": anchor.constraintLessThanOrEqualToConstant_}[relation]
    make(width).setActive_(True)
    return view


def hide(view, hidden: bool = True):
    if view is not None:
        view.setHidden_(bool(hidden))


def show(view, shown: bool = True):
    hide(view, not shown)


def wire(control, fn):
    control.fn = fn
    control.setTarget_(control)
    control.setAction_("fire:")
    return control


class CButton(NSButton):
    def fire_(self, sender):
        if getattr(self, "fn", None):
            self.fn(self)


class CPopUp(NSPopUpButton):
    def fire_(self, sender):
        if getattr(self, "fn", None):
            self.fn(self)


class CSearch(NSSearchField):
    def fire_(self, sender):
        if getattr(self, "fn", None):
            self.fn(self)


class CField(NSTextField):
    def fire_(self, sender):
        if getattr(self, "fn", None):
            self.fn(self)


class CSecure(NSSecureTextField):
    def fire_(self, sender):
        if getattr(self, "fn", None):
            self.fn(self)


class CSegment(NSSegmentedControl):
    def fire_(self, sender):
        if getattr(self, "fn", None):
            self.fn(self)


class CSwitch(NSSwitch):
    def fire_(self, sender):
        if getattr(self, "fn", None):
            self.fn(self)


def button(title: str, fn=None, primary: bool = False, image: str = "", small: bool = False, style: int = 1):
    b = CButton.alloc().init()
    b.setTitle_(title)
    b.setBezelStyle_(style)
    if image:
        img = NSImage.imageWithSystemSymbolName_accessibilityDescription_(image, None)
        if img is not None:
            b.setImage_(img)
            b.setImagePosition_(AppKit.NSImageLeading if title else AppKit.NSImageOnly)
    if primary:
        b.setBezelColor_(NSColor.controlAccentColor())
        b.setKeyEquivalent_("\r")
    if small:
        b.setControlSize_(AppKit.NSControlSizeSmall)
        b.setFont_(NSFont.systemFontOfSize_(11))
    b.setTranslatesAutoresizingMaskIntoConstraints_(False)
    if fn is not None:
        wire(b, fn)
    return b


def checkbox(title: str = "", fn=None, state: int = OFF):
    b = CButton.alloc().init()
    b.setButtonType_(SWITCH)
    b.setTitle_(title)
    b.setAllowsMixedState_(True)
    b.setState_(state)
    b.setTranslatesAutoresizingMaskIntoConstraints_(False)
    if fn is not None:
        wire(b, fn)
    return b


def icon_button(name: str, color, fn, tip: str = "", size: float = 12):
    b = CButton.alloc().init()
    b.setBordered_(False)
    img = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, tip or None)
    if img is not None:
        img = img.imageWithSymbolConfiguration_(AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, 0))
        b.setImage_(img)
    b.setImagePosition_(AppKit.NSImageOnly)
    if color is not None:
        b.setContentTintColor_(color)
    b.setToolTip_(tip)
    b.setTranslatesAutoresizingMaskIntoConstraints_(False)
    wire(b, fn)
    return b


# One look for "done / no issue" everywhere: the same green checkmark, same size.
DONE_SYMBOL, DONE_SIZE = "checkmark", 11


def done_mark(tip: str = ""):
    view = symbol(DONE_SYMBOL, DONE_SIZE, NSColor.systemGreenColor(), label=tip or "Done")
    if tip:
        view.setToolTip_(tip)
    return view


def note(kind: str = "bad"):
    """A message line: red for errors, orange for warnings, green for good news. Hidden until set."""
    colors = {"bad": NSColor.systemRedColor(), "warn": NSColor.systemOrangeColor(), "good": NSColor.systemGreenColor(),
              "plain": NSColor.secondaryLabelColor()}
    field = label("", wrap=True, color=colors[kind], select=True)
    field.setHidden_(True)
    return field


def say(field, text: str, title: str = ""):
    field.setStringValue_((f"{title} " if title else "") + (text or ""))
    show(field, bool(text))


def scroll(document, vertical: bool = True, border: bool = False):
    view = NSScrollView.alloc().init()
    view.setDocumentView_(document)
    view.setHasVerticalScroller_(vertical)
    view.setAutohidesScrollers_(True)
    view.setBorderType_(AppKit.NSBezelBorder if border else AppKit.NSNoBorder)
    view.setDrawsBackground_(False)
    view.setTranslatesAutoresizingMaskIntoConstraints_(False)
    return view


class Flipped(NSView):
    def isFlipped(self):
        return True


def scrolling_stack(content, border: bool = False):
    """A vertical stack that scrolls, starting at the top."""
    doc = Flipped.alloc().init()
    doc.setTranslatesAutoresizingMaskIntoConstraints_(False)
    doc.addSubview_(content)
    pin(content, doc)
    view = scroll(doc, border=border)
    clip = view.contentView()
    doc.topAnchor().constraintEqualToAnchor_(clip.topAnchor()).setActive_(True)
    doc.leadingAnchor().constraintEqualToAnchor_(clip.leadingAnchor()).setActive_(True)
    doc.trailingAnchor().constraintEqualToAnchor_(clip.trailingAnchor()).setActive_(True)
    return view


def bullets(items, color=None, width: float = 0):
    return stack([label("•  " + item, wrap=True, color=color, width=width, select=True) for item in items], spacing=4)


def replace_children(container, views):
    for old in list(container.arrangedSubviews()):
        container.removeArrangedSubview_(old)
        old.removeFromSuperview()
    for v in views:
        if v is not None:
            container.addArrangedSubview_(v)


def grid(rows, header=None):
    """A small table of plain text, for the numbers in the sheets."""
    lines = []
    if header:
        lines.append([label(h, size=11, bold=True, color=NSColor.secondaryLabelColor()) for h in header])
    for row in rows:
        lines.append([c if isinstance(c, NSView) else label(str(c), size=12, select=True, wrap=True, width=260) for c in row])
    if not lines:
        return None
    width = max(len(r) for r in lines)
    for r in lines:
        while len(r) < width:
            r.append(label(""))
    view = AppKit.NSGridView.gridViewWithViews_(lines)
    view.setRowSpacing_(4)
    view.setColumnSpacing_(16)
    view.setTranslatesAutoresizingMaskIntoConstraints_(False)
    return view


class UiState:
    """What the user chose for one project while the app runs."""

    def __init__(self) -> None:
        self.level = 1
        self.answers: dict = {}
        self.keep: set = set()
        self.extra: list = []
        self.ticked: list = []
        self.kept: list = []
        self.file = None
        self.off: set = set()
        self.open_rows: set = set()
        self.show_all: set = set()


# =============================================================================== the worker
class Worker:
    """Runs the engine one request at a time, off the main thread. sync: run at once (tests and the screen demo)."""

    def __init__(self, sync: bool = False) -> None:
        self.sync = sync
        self.jobs: queue.Queue = queue.Queue()
        if not sync:
            threading.Thread(target=self._loop, daemon=True).start()

    def submit(self, fn, args, done) -> None:
        if self.sync:
            done(_safely(fn, *args))
        else:
            self.jobs.put((fn, args, done))

    def _loop(self) -> None:
        while True:
            fn, args, done = self.jobs.get()
            result = _safely(fn, *args)
            AppHelper.callAfter(done, result)


def _safely(method, *args):
    try:
        result = method(*args)
    except PermissionError:
        return {"error": "macOS did not let Privatier open this. Add the folder again with Add folder, then try once more."}
    except Exception as exc:  # the type only: the text of an error can quote a cell
        return {"error": f"Something went wrong ({type(exc).__name__}). Your original files were not changed."}
    return {} if result is None else result


def failed(result) -> bool:
    return not isinstance(result, dict) or "error" in result


def error_of(result) -> str:
    return result.get("error", FAILED) if isinstance(result, dict) else FAILED


# =============================================================================== data sources (AppKit calls these)
class SoftRow(AppKit.NSTableRowView):
    """A list row whose selection is a soft rounded band in the accent colour, the same in both lists and whether or
    not the list has the focus, so the text on it stays readable and nothing turns into a grey overlay.
    The table itself draws no selection (highlight style none); the row draws the band when it is selected."""

    def setSelected_(self, selected):
        objc.super(SoftRow, self).setSelected_(selected)
        self.setNeedsDisplay_(True)

    def drawBackgroundInRect_(self, rect):
        objc.super(SoftRow, self).drawBackgroundInRect_(rect)
        if self.isSelected():
            band = AppKit.NSInsetRect(self.bounds(), getattr(self, "inset", 10), 1)
            NSColor.controlAccentColor().colorWithAlphaComponent_(0.18).setFill()
            AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(band, 6, 6).fill()


def soft_row(inset: float = 10):
    row = SoftRow.alloc().init()
    row.inset = inset
    return row


class ProjectsSource(NSObject):
    def tableView_rowViewForRow_(self, table, row):
        return soft_row()

    def numberOfRowsInTableView_(self, table):
        return len(self.c.projects)

    def tableView_viewForTableColumn_row_(self, table, column, row):
        return self.c.project_cell(row)

    def tableViewSelectionDidChange_(self, notification):
        self.c.project_clicked()


class FilesSource(NSObject):
    def tableView_rowViewForRow_(self, table, row):
        return soft_row()
    def numberOfRowsInTableView_(self, table):
        return self.c.file_rows_count()

    def tableView_viewForTableColumn_row_(self, table, column, row):
        return self.c.file_cell(row)

    def tableViewSelectionDidChange_(self, notification):
        self.c.file_clicked()


class Item(NSObject):
    """One row of the outline: a file, a section heading, a column or kind of finding, a value, or 'show all'."""


class OutlineSource(NSObject):
    def outlineView_numberOfChildrenOfItem_(self, view, item):
        return len(self.c.children(item))

    def outlineView_child_ofItem_(self, view, index, item):
        return self.c.children(item)[index]

    def outlineView_isItemExpandable_(self, view, item):
        return item is not None and item.kind in ("file", "node") and bool(item.expandable)


    def outlineView_viewForTableColumn_item_(self, view, column, item):
        return self.c.outline_cell(None if column is None else column.identifier(), item)

    def outlineView_heightOfRowByItem_(self, view, item):
        return 22 if item is not None and item.kind == "section" else 24

    def outlineView_shouldSelectItem_(self, view, item):
        return item.kind != "section"

    def outlineViewItemDidExpand_(self, notification):
        self.c.row_toggled(notification.userInfo()["NSObject"], True)

    def outlineViewItemDidCollapse_(self, notification):
        self.c.row_toggled(notification.userInfo()["NSObject"], False)

    def outlineViewColumnDidResize_(self, notification):
        self.c.fit_columns()


class SplitDelegate(NSObject):
    def splitViewDidResizeSubviews_(self, notification):
        self.c.fit_columns()


class KeyTable(NSTableView):
    """The project list: Delete removes the selected project from the list (after asking)."""

    def keyDown_(self, event):
        if event.keyCode() in (51, 117) and getattr(self, "on_delete", None):
            self.on_delete()
            return
        objc.super(KeyTable, self).keyDown_(event)


class Sheet(NSPanel):
    """A sheet: Escape closes it, unless work is under way."""

    def cancelOperation_(self, sender):
        if getattr(self, "on_cancel", None):
            self.on_cancel()


class DropView(NSView):
    """The whole window takes a dropped folder (or, while restoring, the results)."""

    def draggingEntered_(self, info):
        return self.c.drag_enter()

    def draggingUpdated_(self, info):
        return self.c.drag_enter()

    def draggingExited_(self, info):
        self.c.drag_leave()

    def performDragOperation_(self, info):
        urls = info.draggingPasteboard().readObjectsForClasses_options_(
            [NSURL], {AppKit.NSPasteboardURLReadingFileURLsOnlyKey: True}
        ) or []
        self.c.dropped([str(u.path()) for u in urls])
        return True


class PopoverDelegate(NSObject):
    def popoverDidClose_(self, notification):
        self.c.popover_closed()


class ToolbarDelegate(NSObject):
    def toolbar_itemForItemIdentifier_willBeInsertedIntoToolbar_(self, toolbar, identifier, flag):
        return self.c.toolbar_item(identifier)

    def toolbarAllowedItemIdentifiers_(self, toolbar):
        return self.c.toolbar_all()

    def toolbarDefaultItemIdentifiers_(self, toolbar):
        return self.c.toolbar_shown()


class AppDelegate(NSObject):
    def applicationDidFinishLaunching_(self, notification):
        self.c.start()

    def applicationShouldTerminateAfterLastWindowClosed_(self, app):
        return True

    def addFolder_(self, sender):
        self.c.add_project()

    def removeProject_(self, sender):
        if self.c.current:
            self.c.ask_remove(self.c.current)

    def find_(self, sender):
        self.c.focus_search()

    def showAbout_(self, sender):
        NSApp.orderFrontStandardAboutPanelWithOptions_({"ApplicationName": "Privatier", "Version": __version__})


# =============================================================================== the window
class Controller:
    def __init__(self, session: AppSession | None = None, sync: bool = False) -> None:
        self.session = session or AppSession()
        self.worker = Worker(sync)
        self.sync = sync
        self.projects: list = []
        self.current = None
        self.scan = None
        self.preview = None
        self.busy = False
        self.working = 0
        self.sheet = None  # "setup", "copy" or None
        self.locked = False
        self.mode = "copy"
        self.uis: dict = {}
        self.by_id: dict = {}
        self.points: dict = {}
        self.nodes: dict = {}
        self.restore = {"paths": [], "info": None, "output": ""}
        self.output = ""
        self.ai_ready = False
        self.started = False
        self.runs = {"files": 0, "keep": 0, "refresh": 0}
        self.adding = False
        self.timers: dict = {}
        self.status_labels: list = []
        self.pop_ids: list = []
        self.pop_anchor = None
        self.outline_pending = False
        self.suppress = 0
        self.select_guard = False
        self.build()

    # ----------------------------------------------------------------------- building the window
    def build(self) -> None:
        style = (AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable
                 | AppKit.NSWindowStyleMaskMiniaturizable | AppKit.NSWindowStyleMaskResizable)
        self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, 1040, 760), style, AppKit.NSBackingStoreBuffered, False)
        self.window.setTitle_("Privatier")
        self.window.setMinSize_((860, 600))
        self.window.setRestorable_(False)  # nothing about the window is written to disk by macOS
        self.window.setReleasedWhenClosed_(False)
        self.window.setTabbingMode_(AppKit.NSWindowTabbingModeDisallowed)

        root = DropView.alloc().init()
        root.c = self
        root.registerForDraggedTypes_([AppKit.NSPasteboardTypeFileURL])
        self.window.setContentView_(root)

        self.build_toolbar()
        outer = NSSplitView.alloc().init()
        outer.setVertical_(True)
        outer.setDividerStyle_(AppKit.NSSplitViewDividerStyleThin)
        outer.setAutosaveName_("PrivatierSidebar")
        root.addSubview_(outer)
        pin(outer, root)
        self.outer = outer
        outer.addSubview_(self.build_sidebar())
        self.main = NSView.alloc().init()
        outer.addSubview_(self.main)
        outer.setHoldingPriority_forSubviewAtIndex_(260, 0)
        self.outer_delegate = SplitDelegate.alloc().init()
        self.outer_delegate.c = self
        outer.setDelegate_(self.outer_delegate)
        self.build_main()
        self.build_dropover(root)
        self.build_setup_sheet()
        self.build_copy_sheet()
        self.build_popover()
        self.window.center()

    def build_toolbar(self) -> None:
        self.status_button = button("No issues", lambda b: self.open_setup("points"), style=AppKit.NSBezelStyleRecessed)
        self.status_button.setBordered_(False)
        self.protection_button = button("Level 1 · Pseudonymised", lambda b: self.open_setup("protection"),
                                        image="shield.lefthalf.filled")
        self.protection_button.setToolTip_("Protection: how much detail the copy keeps. Click to change it.")
        self.mode_control = CSegment.segmentedControlWithLabels_trackingMode_target_action_(
            ["Make a copy", "Restore"], AppKit.NSSegmentSwitchTrackingSelectOne, None, None)
        wire(self.mode_control, lambda c: self.set_mode("restore" if c.selectedSegment() == 1 else "copy"))
        self.mode_control.setSelectedSegment_(0)
        for at in (0, 1):  # both halves the same width, so the switch looks balanced
            self.mode_control.setWidth_forSegment_(86, at)
        self.copy_button = button("Run", lambda b: self.open_copy())
        self.copy_button.setBezelColor_(NSColor.controlAccentColor())
        self.copy_button.setToolTip_("Make the copy with the chosen protection. You confirm in the next step.")
        fixed_width(self.copy_button, 52, "ge")
        line = NSBox.alloc().init()
        line.setBoxType_(AppKit.NSBoxSeparator)
        line.setTranslatesAutoresizingMaskIntoConstraints_(False)
        line.heightAnchor().constraintEqualToConstant_(20).setActive_(True)
        line.widthAnchor().constraintEqualToConstant_(1).setActive_(True)
        self.items = {"status": self.status_button, "protection": self.protection_button, "sep": line,
                      "mode": self.mode_control, "copy": self.copy_button}
        self.toolbar_items: dict = {}
        self.toolbar_ids = [AppKit.NSToolbarFlexibleSpaceItemIdentifier, "mode", "copy"]
        self.toolbar_delegate = ToolbarDelegate.alloc().init()
        self.toolbar_delegate.c = self
        toolbar = NSToolbar.alloc().initWithIdentifier_("PrivatierToolbar")
        toolbar.setDelegate_(self.toolbar_delegate)
        toolbar.setDisplayMode_(AppKit.NSToolbarDisplayModeIconOnly)
        toolbar.setAllowsUserCustomization_(False)
        self.window.setToolbar_(toolbar)
        self.window.setToolbarStyle_(AppKit.NSWindowToolbarStyleUnified)
        self.toolbar = toolbar

    def toolbar_item(self, identifier):
        if identifier not in self.items:
            return None
        item = self.toolbar_items.get(identifier)
        if item is None:
            item = NSToolbarItem.alloc().initWithItemIdentifier_(identifier)
            item.setView_(self.items[identifier])
            item.setLabel_({"status": "Issues", "protection": "Protection", "sep": "", "mode": "Mode", "copy": "Copy"}[identifier])
            self.toolbar_items[identifier] = item
        return item

    def toolbar_all(self):
        return [AppKit.NSToolbarFlexibleSpaceItemIdentifier, "status", "protection", "sep", "mode", "copy"]

    def toolbar_shown(self):
        return list(self.toolbar_ids)

    def set_toolbar(self, ids) -> None:
        ids = [AppKit.NSToolbarFlexibleSpaceItemIdentifier, *ids]
        if ids == self.toolbar_ids:
            return
        self.toolbar_ids = ids
        while self.toolbar.items():
            self.toolbar.removeItemAtIndex_(0)
        for at, identifier in enumerate(ids):
            self.toolbar.insertItemWithItemIdentifier_atIndex_(identifier, at)

    def build_sidebar(self):
        side = NSVisualEffectView.alloc().init()
        side.setMaterial_(AppKit.NSVisualEffectMaterialSidebar)
        side.setBlendingMode_(AppKit.NSVisualEffectBlendingModeBehindWindow)
        fixed_width(side, 150, "ge")
        fixed_width(side, 360, "le")
        self.projects_title = muted("Projects", size=11, bold=True)
        table = KeyTable.alloc().init()
        table.on_delete = lambda: self.current and self.ask_remove(self.current)
        column = NSTableColumn.alloc().initWithIdentifier_("project")
        table.addTableColumn_(column)
        table.setHeaderView_(None)
        table.setStyle_(AppKit.NSTableViewStyleSourceList)
        # Source-list layout and sidebar background, but the same soft selection band as the files list (SoftRow).
        table.setSelectionHighlightStyle_(AppKit.NSTableViewSelectionHighlightStyleNone)
        table.setBackgroundColor_(NSColor.clearColor())
        table.setRowHeight_(26)
        self.projects_source = ProjectsSource.alloc().init()
        self.projects_source.c = self
        table.setDataSource_(self.projects_source)
        table.setDelegate_(self.projects_source)
        menu = NSMenu.alloc().init()
        item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Remove from List…", "fire:", "")
        remover = CButton.alloc().init()
        wire(remover, lambda b: self.remove_clicked())
        item.setTarget_(remover)
        self._menu_target = remover
        menu.addItem_(item)
        table.setMenu_(menu)
        self.projects_table = table
        list_view = scroll(table)
        list_view.setDrawsBackground_(False)
        add = button("Add folder…", lambda b: self.add_project(), image="plus")
        add.setBordered_(False)
        add.setToolTip_("Command-O")
        self.status_error = note("bad")
        self.ai_switch = CSwitch.alloc().init()
        self.ai_switch.setControlSize_(AppKit.NSControlSizeSmall)
        wire(self.ai_switch, lambda s: self.ai_changed())
        ai_row = stack([label("Local AI"), NSView.alloc().init(), self.ai_switch], H)
        self.ai_note = muted("", size=11, wrap=True, width=200)
        self.ai_note.setHidden_(True)
        lock = stack([symbol("lock.fill", 10, NSColor.secondaryLabelColor()),
                      muted("Nothing leaves this computer.", size=11)], H, spacing=4)
        self.version_label = label(f"Version {__version__}", size=11, color=NSColor.tertiaryLabelColor(), select=True)
        foot = stack([ai_row, self.ai_note, lock, self.version_label], spacing=6)
        # The list runs edge to edge, as in Finder: its rows draw their own inset selection band, and the heading
        # lines up with the folder icons in the rows.
        heading = stack([self.projects_title], H, insets=(0, SIDE_TEXT, 0, 0))
        self.projects_heading = heading
        lower = stack([add, self.status_error, foot], spacing=8, insets=(0, SIDE_TEXT - 2, 0, 14))
        content = stack([heading, list_view, lower], spacing=8, insets=(12, 0, 14, 0))
        content.setDistribution_(AppKit.NSStackViewDistributionFill)
        list_view.setContentHuggingPriority_forOrientation_(1, V)
        for v in (list_view, lower):
            v.leadingAnchor().constraintEqualToAnchor_(content.leadingAnchor()).setActive_(True)
            v.trailingAnchor().constraintEqualToAnchor_(content.trailingAnchor()).setActive_(True)
        foot.leadingAnchor().constraintEqualToAnchor_constant_(lower.leadingAnchor(), SIDE_TEXT).setActive_(True)
        foot.trailingAnchor().constraintEqualToAnchor_constant_(lower.trailingAnchor(), -14).setActive_(True)
        ai_row.trailingAnchor().constraintEqualToAnchor_(foot.trailingAnchor()).setActive_(True)
        side.addSubview_(content)
        pin(content, side)
        side.setFrameSize_((210, 600))
        return side

    def build_main(self) -> None:
        main = self.main
        self.progress = NSProgressIndicator.alloc().init()
        self.progress.setStyle_(AppKit.NSProgressIndicatorStyleBar)
        self.progress.setIndeterminate_(True)
        self.progress.setControlSize_(AppKit.NSControlSizeSmall)
        self.progress.setTranslatesAutoresizingMaskIntoConstraints_(False)
        self.progress.setHidden_(True)
        main.addSubview_(self.progress)
        self.progress.topAnchor().constraintEqualToAnchor_(main.topAnchor()).setActive_(True)
        self.progress.leadingAnchor().constraintEqualToAnchor_(main.leadingAnchor()).setActive_(True)
        self.progress.trailingAnchor().constraintEqualToAnchor_(main.trailingAnchor()).setActive_(True)
        self.progress.heightAnchor().constraintEqualToConstant_(6).setActive_(True)

        # Nothing open
        self.blank_title = label("", size=20, bold=True)
        self.blank_text = muted("", wrap=True, width=380, select=True)
        self.blank_button = button("Add folder…", lambda b: self.add_project())
        self.blank = stack([self.blank_title, self.blank_text, self.blank_button], spacing=10, align=CENTER_X)
        self.center_in(self.blank, main)
        # Opening
        self.opening_head, self.opening_sub = label("", size=15, bold=True), muted("", size=12)
        spinner = self.spinner()
        self.opening = stack([spinner, self.opening_head, self.opening_sub], spacing=8, align=CENTER_X)
        self.status_labels.append((self.opening_head, self.opening_sub))
        self.center_in(self.opening, main)
        hide(self.opening)
        # Files and what was found
        self.panes = NSSplitView.alloc().init()
        self.panes.setVertical_(True)
        self.panes.setDividerStyle_(AppKit.NSSplitViewDividerStyleThin)
        self.panes.setAutosaveName_("PrivatierPanes")
        main.addSubview_(self.panes)
        pin(self.panes, main)
        self.panes.addSubview_(self.build_files())
        self.panes.addSubview_(self.build_detail())
        self.panes.setHoldingPriority_forSubviewAtIndex_(255, 0)
        self.split_delegate = SplitDelegate.alloc().init()
        self.split_delegate.c = self
        self.panes.setDelegate_(self.split_delegate)
        hide(self.panes)
        # Restore
        self.restore_view = self.build_restore()
        main.addSubview_(self.restore_view)
        pin(self.restore_view, main)
        hide(self.restore_view)

    def center_in(self, view, parent) -> None:
        parent.addSubview_(view)
        view.centerXAnchor().constraintEqualToAnchor_(parent.centerXAnchor()).setActive_(True)
        view.centerYAnchor().constraintEqualToAnchor_constant_(parent.centerYAnchor(), -30).setActive_(True)
        view.widthAnchor().constraintLessThanOrEqualToAnchor_constant_(parent.widthAnchor(), -40).setActive_(True)

    def spinner(self):
        s = NSProgressIndicator.alloc().init()
        s.setStyle_(AppKit.NSProgressIndicatorStyleSpinning)
        s.setControlSize_(AppKit.NSControlSizeRegular)
        s.setTranslatesAutoresizingMaskIntoConstraints_(False)
        s.startAnimation_(None)
        return s

    def build_files(self):
        pane = NSView.alloc().init()
        fixed_width(pane, 160, "ge")
        fixed_width(pane, 560, "le")
        table = NSTableView.alloc().init()
        table.addTableColumn_(NSTableColumn.alloc().initWithIdentifier_("file"))
        table.setHeaderView_(None)
        table.setStyle_(AppKit.NSTableViewStyleFullWidth)
        table.setRowHeight_(26)
        table.setSelectionHighlightStyle_(AppKit.NSTableViewSelectionHighlightStyleNone)  # SoftRow draws it
        self.files_source = FilesSource.alloc().init()
        self.files_source.c = self
        table.setDataSource_(self.files_source)
        table.setDelegate_(self.files_source)
        self.files_table = table
        list_view = scroll(table)
        list_view.setAutomaticallyAdjustsContentInsets_(False)
        list_view.setContentInsets_(AppKit.NSEdgeInsets(6, 0, 6, 0))  # the first row sits clear of the toolbar
        self.files_error = note("bad")
        content = stack([list_view, self.files_error], spacing=4, insets=(0, 0, 6, 0))
        list_view.leadingAnchor().constraintEqualToAnchor_(content.leadingAnchor()).setActive_(True)
        list_view.trailingAnchor().constraintEqualToAnchor_(content.trailingAnchor()).setActive_(True)
        list_view.setContentHuggingPriority_forOrientation_(1, V)
        pane.addSubview_(content)
        pin(content, pane)
        pane.setFrameSize_((250, 600))
        return pane

    def build_detail(self):
        pane = NSView.alloc().init()
        fixed_width(pane, 420, "ge")
        self.detail_line = muted("", size=12, select=True)
        self.filter = CSearch.alloc().init()
        self.filter.setPlaceholderString_("Search")
        self.filter.setToolTip_("Command-F")
        self.filter.setSendsSearchStringImmediately_(True)
        wire(self.filter, lambda f: self.render_outline(False))
        fixed_width(self.filter, 200)
        head = stack([self.detail_line, NSView.alloc().init(), self.filter], H, insets=(8, 14, 6, 10))

        outline = NSOutlineView.alloc().init()
        columns = [("name", "Column", 230, 110), ("kind", "Kind", 110, 60), ("becomes", "Becomes", 150, 70),
                   ("found", "Found", 52, 44), ("replace", "Replace", 60, 56)]
        for ident, title, width, low in columns:
            col = NSTableColumn.alloc().initWithIdentifier_(ident)
            col.setTitle_(title)
            col.setWidth_(width)
            col.setMinWidth_(low)
            col.setResizingMask_(AppKit.NSTableColumnUserResizingMask | (AppKit.NSTableColumnAutoresizingMask if ident == "name" else 0))
            if ident in ("found", "replace"):
                col.headerCell().setAlignment_(AppKit.NSTextAlignmentCenter)
            outline.addTableColumn_(col)
        outline.setOutlineTableColumn_(outline.tableColumnWithIdentifier_("name"))
        outline.setColumnAutoresizingStyle_(AppKit.NSTableViewNoColumnAutoresizing)  # fit_columns does it
        outline.setIntercellSpacing_((10, 0))
        outline.setStyle_(AppKit.NSTableViewStyleFullWidth)
        outline.setRowHeight_(24)
        outline.setIndentationPerLevel_(14)
        outline.setAutoresizesOutlineColumn_(False)
        outline.setAllowsColumnReordering_(False)
        outline.setAutosaveName_("PrivatierOutline")  # widths only: what is open is never written down
        outline.setAutosaveTableColumns_(True)
        outline.setAutosaveExpandedItems_(False)
        outline.setFloatsGroupRows_(False)
        self.outline_source = OutlineSource.alloc().init()
        self.outline_source.c = self
        outline.setDataSource_(self.outline_source)
        outline.setDelegate_(self.outline_source)
        self.outline = outline
        self.outline_scroll = scroll(outline)
        self.outline_scroll.setHasHorizontalScroller_(True)
        self.found_note = muted("", wrap=True, width=380, select=True)
        middle = NSView.alloc().init()
        middle.setTranslatesAutoresizingMaskIntoConstraints_(False)
        middle.addSubview_(self.outline_scroll)
        pin(self.outline_scroll, middle)
        middle.addSubview_(self.found_note)
        self.found_note.topAnchor().constraintEqualToAnchor_constant_(middle.topAnchor(), 24).setActive_(True)
        self.found_note.centerXAnchor().constraintEqualToAnchor_(middle.centerXAnchor()).setActive_(True)
        hide(self.found_note)

        self.term = CField.alloc().init()
        self.term.setPlaceholderString_("Potential identifier")
        self.term.setToolTip_("Type a value that could identify someone, such as a name. If it is still in a file, "
                              "it is replaced and the files are read again.")
        self.term.cell().setScrollable_(True)
        self.term.setAutomaticTextCompletionEnabled_(False) if hasattr(self.term, "setAutomaticTextCompletionEnabled_") else None
        wire(self.term, lambda f: self.add_term())
        fixed_width(self.term, 190)
        self.find_button = button("Find everywhere", lambda b: self.add_term())
        self.tokens = stack([], H, spacing=6)
        self.tokens.setClippingResistancePriority_forOrientation_(250, H)
        spot_row = stack([muted("Spot check:", keep=True), self.term, self.find_button, self.tokens], H, spacing=8)
        self.spot_result = stack([], H, spacing=4)
        self.spot_result.setHidden_(True)
        self.add_error = note("bad")
        self.add_error.setPreferredMaxLayoutWidth_(380)
        bottom = stack([spot_row, self.spot_result, self.add_error], spacing=6, insets=(8, 14, 10, 14))

        line1, line2 = NSBox.alloc().init(), NSBox.alloc().init()
        for ln in (line1, line2):
            ln.setBoxType_(AppKit.NSBoxSeparator)
        content = stack([head, line1, middle, line2, bottom], spacing=0)
        for v in (head, line1, middle, line2, bottom):
            v.leadingAnchor().constraintEqualToAnchor_(content.leadingAnchor()).setActive_(True)
            v.trailingAnchor().constraintEqualToAnchor_(content.trailingAnchor()).setActive_(True)
        middle.setContentHuggingPriority_forOrientation_(1, V)
        middle.setContentCompressionResistancePriority_forOrientation_(1, V)
        pane.addSubview_(content)
        pin(content, pane)
        return pane

    def build_dropover(self, root) -> None:
        over = NSBox.alloc().init()
        over.setBoxType_(AppKit.NSBoxCustom)
        over.setFillColor_(NSColor.controlAccentColor().colorWithAlphaComponent_(0.10))
        over.setBorderColor_(NSColor.controlAccentColor())
        over.setBorderWidth_(2)
        over.setCornerRadius_(10)
        over.setTitlePosition_(AppKit.NSNoTitle)
        self.drop_text = label("", size=15, bold=True, color=NSColor.controlAccentColor())
        inner = stack([symbol("arrow.down.doc", 28, NSColor.controlAccentColor()), self.drop_text], spacing=8, align=CENTER_X)
        over.contentView().addSubview_(inner)
        inner.centerXAnchor().constraintEqualToAnchor_(over.contentView().centerXAnchor()).setActive_(True)
        inner.centerYAnchor().constraintEqualToAnchor_(over.contentView().centerYAnchor()).setActive_(True)
        root.addSubview_(over)
        pin(over, root, (8, 8, 8, 8))
        over.setHidden_(True)
        self.dropover = over

    # ----------------------------------------------------------------------- status: what is being done right now
    def set_status(self, value: str) -> None:
        head, _, sub = (value or "").partition(" · ")
        for h, s in self.status_labels:
            h.setStringValue_(head)
            s.setStringValue_(sub)

    def call(self, message, fn, *args, done) -> None:
        """Runs an engine request on the worker; while it runs, the engine's own status is shown."""
        self.set_status(message)
        timer = None
        if not self.sync:
            def tick(_):
                status = self.session.status
                if status:
                    self.set_status(status)
            timer = NSTimer.scheduledTimerWithTimeInterval_repeats_block_(0.7, True, tick)

        def finished(result):
            if timer is not None:
                timer.invalidate()
            done(result)

        self.worker.submit(fn, args, finished)

    def later(self, name: str, seconds: float, fn) -> None:
        """Waits a moment, so several ticks in a row make one request."""
        old = self.timers.pop(name, None)
        if old is not None:
            old.invalidate()
        if self.sync:
            fn()
            return
        def fire(timer):
            self.timers.pop(name, None)
            fn()

        self.timers[name] = NSTimer.scheduledTimerWithTimeInterval_repeats_block_(seconds, False, fire)

    def cancel(self, name: str) -> None:
        old = self.timers.pop(name, None)
        if old is not None:
            old.invalidate()

    def work(self, step: int) -> None:
        self.working += step
        self.render_chrome()

    # ----------------------------------------------------------------------- starting
    def start(self) -> None:
        self.window.makeKeyAndOrderFront_(None)
        self.ai_ready = ai_model_ready()
        self.ai_switch.setState_(ON if self.ai_ready else OFF)
        self.ai_switch.setEnabled_(self.ai_ready)
        say(self.ai_note, "" if self.ai_ready else AI_MISSING)
        try:
            listing = self.session.projects()
        except Exception:
            say(self.status_error, FAILED)
            listing = []
        self.set_projects({"projects": listing})
        self.show_empty()
        self.started = True

    def ui(self) -> UiState:
        return self.uis[self.current]

    def level(self) -> dict:
        return self.scan["levels"][self.ui().level - 1]

    def project(self, project_id):
        return next((p for p in self.projects if p["id"] == project_id), None)

    # ----------------------------------------------------------------------- the toolbar and which view is shown
    def render_chrome(self) -> None:
        p = self.project(self.current)
        s = self.scan
        self.window.setTitle_(p["name"] if p else "Privatier")
        facts = []
        if s:
            facts.append(plural(s["tables"], "table"))
            if s["other_files"]:
                facts.append(plural(s["other_files"], "other file"))
            if s["unsupported"]:
                facts.append(f"{len(s['unsupported'])} not supported")
        self.window.setSubtitle_(" · ".join(facts))
        idle = bool(s) and not self.busy and not self.working
        restoring = self.mode == "restore"
        self.copy_button.setEnabled_(idle)
        self.mode_control.setEnabled_(idle and not self.locked)
        self.mode_control.setSelectedSegment_(1 if restoring else 0)
        show(self.progress, self.busy or self.working > 0)
        if self.busy or self.working:
            self.progress.startAnimation_(None)
        else:
            self.progress.stopAnimation_(None)
        show(self.opening, self.busy)
        show(self.panes, bool(s) and not self.busy and not restoring)
        show(self.restore_view, bool(s) and not self.busy and restoring)
        show(self.blank, not s and not self.busy)
        if s and not self.busy and not restoring:
            self.render_toolbar()
            self.set_toolbar(["status", "protection", "sep", "mode", "copy"])
        elif restoring:
            self.set_toolbar(["mode"])
        else:
            self.set_toolbar(["mode", "copy"])

    def all_notes(self) -> list:
        return [*self.scan["notes"], *([] if self.scan["used_ai"] else [NO_AI])]

    def render_toolbar(self) -> None:
        lv = self.level()
        self.protection_button.setTitle_(f"Level {lv['number']} · {lv['name']}")
        self.protection_button.setAccessibilityLabel_(f"Protection: level {lv['number']}, {lv['name']}. Change it.")
        total, open_, notes = len(self.points), self.unanswered(), len(self.all_notes())
        b = self.status_button
        name, color = ("exclamationmark.circle.fill", NSColor.systemOrangeColor()) if open_ else (DONE_SYMBOL, NSColor.systemGreenColor())
        img = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
        if img is not None:  # the same size for the mark either way, close to the size of the words
            img = img.imageWithSymbolConfiguration_(AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_(13, 0))
        b.setImage_(img)
        b.setImagePosition_(AppKit.NSImageLeading)
        b.setContentTintColor_(color)
        b.setTitle_(plural(open_, "issue") if open_ else "No issues")
        words = (f"{plural(open_, 'issue')}: what the data does not settle. Click to see them." if open_
                 else "All issues are settled. Click to see them again." if total
                 else "No issues. Click for a few things good to know." if notes
                 else "No issues: nothing unclear was found.")
        b.setToolTip_(words)
        b.setEnabled_(bool(total or notes))

    # ----------------------------------------------------------------------- projects
    def set_projects(self, result) -> None:
        self.projects = result.get("projects") or []
        for pid in list(self.uis):
            if not self.project(pid):
                del self.uis[pid]
        if self.current and not self.project(self.current):
            self.current = None
        self.render_projects()

    def render_projects(self) -> None:
        self.select_guard = True
        self.projects_table.reloadData()
        at = next((i for i, p in enumerate(self.projects) if p["id"] == self.current), -1)
        if at >= 0:
            self.projects_table.selectRowIndexes_byExtendingSelection_(AppKit.NSIndexSet.indexSetWithIndex_(at), False)
        else:
            self.projects_table.deselectAll_(None)
        self.select_guard = False
        show(self.projects_heading, bool(self.projects))

    def project_cell(self, row: int):
        p = self.projects[row]
        parts = [symbol("folder.fill" if p["available"] else "folder", 13, NSColor.controlAccentColor()),
                 label(p["name"], cut=5)]
        if not p["available"]:
            parts.append(symbol("exclamationmark.triangle.fill", 11, NSColor.systemOrangeColor()))
        view = stack(parts, H, spacing=6, insets=(0, 2, 0, 4))
        view.setToolTip_(p["path"] if p["available"] else UNREACHABLE)
        return view

    def project_clicked(self) -> None:
        if self.select_guard:
            return
        row = self.projects_table.selectedRow()
        if row < 0 or row >= len(self.projects):
            return
        pid = self.projects[row]["id"]
        if self.busy or self.sheet or self.locked:
            self.render_projects()  # no switching while something is under way
            return
        self.select_project(pid)

    def remove_clicked(self) -> None:
        row = self.projects_table.clickedRow()
        if 0 <= row < len(self.projects):
            self.ask_remove(self.projects[row]["id"])

    def show_empty(self) -> None:
        self.scan = None
        if not self.projects:
            self.render_blank("Add a project folder", ONLY_HERE, True)
        else:
            self.render_blank("Choose a project", "Choose a project on the left, or add another folder.", False)
        self.render_chrome()

    def render_blank(self, title: str, message: str, action: bool) -> None:
        self.blank_title.setStringValue_(title)
        self.blank_text.setStringValue_(message)
        show(self.blank_button, action)

    def choose_folder(self):
        panel = NSOpenPanel.openPanel()
        panel.setCanChooseFiles_(False)
        panel.setCanChooseDirectories_(True)
        panel.setCanCreateDirectories_(True)
        panel.setAllowsMultipleSelection_(False)
        panel.setMessage_("Choose the folder of one project.")
        panel.setPrompt_("Add Folder")
        if panel.runModal() == AppKit.NSModalResponseOK:
            return [str(u.path()) for u in panel.URLs()]
        return None

    def add_project(self, paths=None) -> None:
        if self.busy or self.sheet or self.locked:
            return
        hide(self.status_error)
        paths = paths or self.choose_folder()
        if not paths:
            return
        result = _safely(self.session.add_project, paths)
        if failed(result):
            say(self.status_error, error_of(result), "This folder could not be added.")
            return
        self.set_projects(result)
        if result.get("added"):
            self.uis.pop(result["added"], None)
            self.select_project(result["added"], again=True)
        elif not self.current:
            self.show_empty()

    def ask_remove(self, project_id) -> None:
        p = self.project(project_id)
        if not p or self.busy or self.sheet or self.locked:
            return
        alert = NSAlert.alloc().init()
        alert.setMessageText_(f"Remove “{p['name']}” from the list?")
        alert.setInformativeText_("Nothing is deleted: the folder and everything in it stay where they are.")
        alert.addButtonWithTitle_("Remove")
        alert.addButtonWithTitle_("Cancel")

        def answered(code):
            if code != AppKit.NSAlertFirstButtonReturn:
                return
            result = _safely(self.session.remove_project, project_id)
            if failed(result):
                say(self.status_error, error_of(result), "That did not work.")
                return
            was_open = project_id == self.current
            self.set_projects(result)
            if was_open or not self.current:
                self.current = None
                self.render_projects()
                self.show_empty()

        if self.sync:
            answered(AppKit.NSAlertFirstButtonReturn)
        else:
            alert.beginSheetModalForWindow_completionHandler_(self.window, answered)

    def select_project(self, project_id, again: bool = False) -> None:
        if self.busy or self.sheet:
            return
        if project_id == self.current and self.scan and not again:
            return
        self.cancel("files")
        self.cancel("keep")
        self.close_popover()
        p = self.project(project_id)
        if not p:
            return
        self.current = project_id
        self.scan = None
        self.mode = "copy"
        hide(self.status_error)
        self.render_projects()
        if not p["available"]:
            self.render_blank(p["name"], UNREACHABLE, True)
            self.render_chrome()
            return
        self.busy = True
        self.render_chrome()
        saved = self.uis.get(project_id)
        use_ai = self.ai_switch.state() == ON

        def opened(result):
            if not failed(result) and saved and saved.off:
                ready = [f["path"] for f in result["files"] if f["status"] == "ready" and f["path"] not in saved.off]
                self.call("Reading your files", self.session.set_files, ready,
                          done=lambda again_: with_words(result if failed(again_) else again_))
                return
            with_words(result)

        def with_words(result):
            if not failed(result) and saved and saved.extra:
                def back(again_):
                    if failed(again_):
                        saved.extra = []
                        finish(result)
                    else:
                        finish(again_)
                self.call("Reading your files", self.session.review, sorted(saved.keep), list(saved.extra), done=back)
                return
            finish(result)

        def finish(result):
            self.busy = False
            self.set_status("")
            if self.current != project_id:
                return
            if failed(result):
                self.render_blank("This project could not be opened", error_of(result), False)
                self.render_chrome()
                return
            if not saved:
                first = UiState()
                first.off = {f["path"] for f in result["files"] if f["status"] == "ready" and not f["selected"]}
                self.uis[project_id] = first
            self.filter.setStringValue_("")
            self.term.setStringValue_("")
            hide(self.files_error)
            hide(self.add_error)
            hide(self.spot_result)
            self.apply_scan(result, False)
            self.open_setup("protection")  # only when a project was opened: never on a later refresh

        self.call("Reading your files", self.session.open_project, project_id, use_ai, done=opened)

    def ai_changed(self) -> None:
        if self.current and self.scan and not self.busy and not self.sheet:
            self.select_project(self.current, again=True)

    def apply_scan(self, result, keep_view: bool) -> None:
        """A new answer from the engine. keep_view: the same list as before, so open rows and the scroll stay."""
        mine = self.ui()
        ids = {q["id"] for q in result["questions"]}
        mine.answers = {k: v for k, v in mine.answers.items() if k in ids}
        if mine.file and not any(f["path"] == mine.file for f in result["files"]):
            mine.file = None
        self.by_id = {}
        for f in result["findings"]:
            f["lower"] = str(f["value"]).lower()
            self.by_id[f["id"]] = f
        self.nodes = {}
        self.scan = result
        self.preview = result["preview"]
        self.close_popover()
        self.index_points()
        self.render_chrome()
        self.render_files()
        self.render_outline(keep_view)
        self.render_tokens()
        if mine.answers or mine.ticked or mine.kept:
            self.refresh()

    # ----------------------------------------------------------------------- issues (open points)
    def open_points(self) -> list:
        return [q for q in self.scan["questions"] if self.ui().level < 3 or not q["letters_only"]]

    def index_points(self) -> None:
        self.points = {q["id"]: q for q in self.open_points()}

    def unanswered(self) -> int:
        answers = self.ui().answers
        return sum(1 for q in self.points.values() if q["id"] not in answers and q["kind"] != "info")

    def point_state(self, ids) -> str:
        answers = self.ui().answers
        found, waiting = False, False
        for qid in ids or []:
            if qid not in self.points:
                continue
            found = True
            if qid not in answers:
                waiting = True
        return "" if not found else "open" if waiting else "done"

    def file_points(self, f) -> tuple:
        answers = self.ui().answers
        total = waiting = 0
        for q in self.points.values():
            if f["path"] in (q["files"] or []):
                total += 1
                if q["id"] not in answers:
                    waiting += 1
        if not total and f["questions"]:
            return f["questions"], f["questions"]
        return total, waiting

    def set_answer(self, q, value) -> None:
        answers = self.ui().answers
        if answers.get(q["id"]) == value:
            answers.pop(q["id"])
        else:
            answers[q["id"]] = value
        if q["kind"] == "column":
            self.refresh()
        self.render_toolbar()
        self.render_files()
        if self.popover.isShown():
            self.outline_pending = True  # the list is drawn again once the little window closes
        else:
            self.render_outline(True)

    def option_buttons(self, q, after):
        chosen = self.ui().answers.get(q["id"])
        buttons = []
        for option in q["options"]:
            b = button(option["label"], lambda _b, v=option["value"]: (self.set_answer(q, v), after()))
            b.setButtonType_(TOGGLE)
            b.setState_(ON if chosen == option["value"] else OFF)
            buttons.append(b)
        row = stack(buttons, H, spacing=6)
        return row

    # ----------------------------------------------------------------------- files of the project
    def file_rows_count(self) -> int:
        return 0 if not self.scan else 1 + len(self.scan["files"])

    def file_icon(self, kind: str):
        name = {"table": "tablecells", "document": "doc.text", "text": "doc.text"}.get(kind, "doc")
        return symbol(name, 13, NSColor.secondaryLabelColor())

    def file_cell(self, row: int):
        mine = self.ui()
        if row == 0:
            parts = [symbol("square.stack", 13, NSColor.secondaryLabelColor()), label("All files", bold=True),
                     NSView.alloc().init(), muted(str(len(self.scan["findings"])), size=11)]
            return stack(parts, H, spacing=6, insets=(0, 40, 0, 18))
        f = self.scan["files"][row - 1]
        out = f["status"] == "left_out"
        off = f["path"] in mine.off
        parts = []
        if out:
            gap = NSView.alloc().init()
            fixed_width(gap, 18)
            parts.append(gap)
        else:
            def toggled(box, path=f["path"]):
                if box.state() == ON:
                    mine.off.discard(path)
                else:
                    mine.off.add(path)
                self.render_files()
                self.later("files", 0.5, self.send_files)
            box = checkbox("", toggled, OFF if off else ON)
            box.setAccessibilityLabel_(f"Include {f['name']} in the copy")
            parts.append(box)
        name = label(f["name"], cut=5, color=NSColor.secondaryLabelColor() if (out or off) else None)
        parts += [self.file_icon(f["kind"]), name, NSView.alloc().init()]
        if out:
            parts.append(muted("left out", size=11))
        else:
            total, waiting = self.file_points(f)
            if total or f["selected"]:
                if waiting:
                    mark = stack([symbol("exclamationmark.circle.fill", 11, NSColor.systemOrangeColor()),
                                  label(str(waiting), size=11, color=NSColor.systemOrangeColor())], H, spacing=2)
                    mark.setToolTip_(f"{plural(waiting, 'issue')} in this file")
                else:
                    mark = done_mark("All issues in this file are settled" if total else "Nothing unclear in this file")
                parts.append(mark)
            if f["found"]:
                parts.append(muted(str(f["found"]), size=11))
        view = stack(parts, H, spacing=6, insets=(0, 16, 0, 18))  # inside the selection band
        view.setToolTip_(f["path"] + (f"\nLeft out: {f['reason']}" if out and f.get("reason") else ""))
        return view

    def render_files(self) -> None:
        self.select_guard = True
        self.files_table.reloadData()
        mine = self.ui()
        at = 0
        if mine.file:
            at = next((i + 1 for i, f in enumerate(self.scan["files"]) if f["path"] == mine.file), 0)
        self.files_table.selectRowIndexes_byExtendingSelection_(AppKit.NSIndexSet.indexSetWithIndex_(at), False)
        self.select_guard = False

    def file_clicked(self) -> None:
        if self.select_guard or not self.scan:
            return
        row = self.files_table.selectedRow()
        path = None if row <= 0 else self.scan["files"][row - 1]["path"]
        if path == self.ui().file:
            return
        self.ui().file = path
        self.close_popover()
        self.render_outline(False)

    def send_files(self) -> None:
        self.runs["files"] += 1
        mine, pid = self.runs["files"], self.current
        hide(self.files_error)
        self.runs["refresh"] += 1
        self.work(+1)
        off = self.ui().off
        ready = [f["path"] for f in self.scan["files"] if f["status"] == "ready" and f["path"] not in off]

        def back(result):
            self.working -= 1
            if mine != self.runs["files"] or pid != self.current:
                self.render_chrome()
                return
            if failed(result):
                self.render_chrome()
                say(self.files_error, error_of(result), "The files could not be updated.")
                return
            self.apply_scan(result, True)

        self.call("Reading your files", self.session.set_files, ready, done=back)

    # ----------------------------------------------------------------------- the outline: what will be replaced
    def is_added(self, f) -> bool:
        return f["source"] == "added" and f["can_keep"] is False

    def is_kept(self, f) -> bool:
        return f["can_keep"] is not False and f["id"] in self.ui().keep

    def kept_count(self) -> int:
        return sum(1 for f in self.scan["findings"] if self.is_kept(f))

    @staticmethod
    def places_text(f) -> str:
        if f["count"] > 0:
            return f"replaced in {plural(f['count'], 'place')}"
        if f["already_replaced"] > 0:
            return "already replaced"
        return "not found in your files"

    @staticmethod
    def is_idle(col) -> bool:
        return col["kind"] == "KEEP" or col["kind"] is None

    def nodes_of(self, path: str) -> list:
        """The rows of one file, in its order: columns sheet by sheet, then what was found in its text."""
        if path in self.nodes:
            return self.nodes[path]
        out = []
        o = (self.scan.get("outline") or {}).get(path)

        def here(ids):
            return [qid for qid in ids or [] if qid in self.points and (not self.points[qid]["files"] or path in self.points[qid]["files"])]

        def values(items):
            rows = []
            for v in items or []:
                f = self.by_id.get(v["id"])
                if f is not None:
                    rows.append({"f": f, "count": v["count"], "q": here(f["questions"])})
            return rows

        if o:
            tables, groups = o.get("tables") or [], o.get("groups") or []
            for t in tables:
                if len(tables) > 1 or groups:
                    out.append({"type": "section", "label": t.get("name") or "Table"})
                for c in t.get("columns") or []:
                    out.append({"type": "column", "key": "c|" + repr(ref_key(c["ref"])), "col": c, "label": c.get("header") or "",
                                "becomes": c.get("becomes") or "", "values": values(c["values"]), "own": c.get("questions") or []})
            if groups and tables:
                out.append({"type": "section", "label": "Text"})
            for g in groups:
                out.append({"type": "group", "key": f"g|{path}|{g['type']}", "group": g, "label": g.get("label") or g["type"],
                            "becomes": g.get("becomes") or "", "values": values(g["values"]), "own": g.get("questions") or []})
            for node in out:
                if "values" in node:
                    node["all"] = [*node["own"], *[q for v in node["values"] for q in v["q"]]]
        self.nodes[path] = out
        return out

    def tick_state(self, values) -> str:
        can = kept = 0
        for v in values:
            if v["f"]["can_keep"] is not False:
                can += 1
                if v["f"]["id"] in self.ui().keep:
                    kept += 1
        return "fixed" if not can else "all" if kept == 0 else "none" if kept == can else "some"

    def item(self, kind: str, **data):
        it = Item.alloc().init()
        it.kind = kind
        it.expandable = False
        it.kids = None
        for k, v in data.items():
            setattr(it, k, v)
        return it

    def render_outline(self, keep_view: bool) -> None:
        """Builds the rows: in 'All files' each file with its columns, otherwise the chosen file's columns."""
        if not self.scan:
            return
        mine = self.ui()
        term = str(self.filter.stringValue() or "").strip().lower()
        chosen = next((f for f in self.scan["files"] if f["path"] == mine.file), None) if mine.file else None
        top = []

        def node_items(path, into):
            section = None
            added = False
            for node in self.nodes_of(path):
                if node["type"] == "section":
                    section = node
                    continue
                vals = node["values"]
                opened = node["key"] in mine.open_rows
                if term:
                    hits = [v for v in vals if term in v["f"]["lower"]]
                    if not hits and term not in node["label"].lower():
                        continue
                    if hits:
                        vals, opened = hits, True
                if section is not None:
                    into.append(self.item("section", label=section["label"]))
                    section = None
                it = self.item("node", node=node, path=path, vals=vals, opened=opened, forced=bool(term))
                it.expandable = bool(node["values"])
                into.append(it)
                added = True
            return added

        if chosen:
            if chosen["status"] != "left_out":
                node_items(chosen["path"], top)
        else:
            for f in self.scan["files"]:
                if f["status"] == "left_out":
                    continue
                nodes = self.nodes_of(f["path"])
                if not nodes:
                    continue
                inside = []
                found = node_items(f["path"], inside)
                if term and not found:
                    continue
                it = self.item("file", file=f, nodes=nodes, opened=("f|" + f["path"]) in mine.open_rows or bool(term))
                it.expandable = True
                it.kids = inside
                top.append(it)
        self.top_items = top
        clip = self.outline_scroll.contentView()
        origin = clip.bounds().origin
        self.suppress += 1
        self.outline.reloadData()
        self.fit_columns()
        for it in top:
            self.expand_if_open(it)
        self.suppress -= 1
        tables = chosen and any(n["type"] == "column" for n in self.nodes_of(chosen["path"]))
        self.outline.tableColumnWithIdentifier_("name").setTitle_("File" if not chosen else "Column" if tables else "Found in the text")
        any_rows = bool(top)
        text = ""
        if chosen and chosen["status"] == "left_out":
            text = f"This file is left out of the copy{': ' + chosen['reason'] if chosen.get('reason') else '.'}"
        elif chosen and chosen["path"] in mine.off:
            text = "This file is not part of the copy. Tick it in the list to include it."
        elif not any_rows and term:
            text = "Nothing found with this in it. If something was missed, use the spot check below."
        elif not any_rows:
            text = ("Nothing was found in this file that needs replacing." if chosen
                    else "Nothing was found that needs replacing. Look through the copy before you upload it.")
        say(self.found_note, text)
        show(self.outline_scroll, any_rows and not (chosen and chosen["path"] in mine.off))
        if keep_view:
            clip.scrollToPoint_(origin)
            self.outline_scroll.reflectScrolledClipView_(clip)
        else:
            self.outline.scrollRowToVisible_(0)
        self.render_line()

    def fit_columns(self) -> None:
        """The columns always fit the pane: Becomes, then Kind give up width first, the names take what is left."""
        if getattr(self, "fitting", False) or not hasattr(self, "outline"):
            return
        room = self.outline_scroll.contentView().frame().size.width
        if room <= 0:
            return
        cols = {str(c.identifier()): c for c in self.outline.tableColumns()}
        room -= self.outline.intercellSpacing().width * len(cols) + 2
        name = cols["name"]
        others = ["kind", "becomes", "found", "replace"]
        self.fitting = True
        try:
            over = sum(cols[k].width() for k in others) + name.minWidth() - room
            for k in ("becomes", "kind"):
                if over <= 0:
                    break
                give = min(over, cols[k].width() - cols[k].minWidth())
                if give > 0:
                    cols[k].setWidth_(cols[k].width() - give)
                    over -= give
            name.setWidth_(max(name.minWidth(), room - sum(cols[k].width() for k in others)))
        finally:
            self.fitting = False

    def expand_if_open(self, it) -> None:
        if it.kind in ("file", "node") and it.expandable and it.opened:
            self.outline.expandItem_(it)
            for kid in self.children(it):
                self.expand_if_open(kid)

    def children(self, it) -> list:
        if it is None:
            return getattr(self, "top_items", [])
        if it.kids is not None:
            return it.kids
        kids = []
        if it.kind == "node":
            mine = self.ui()
            vals = it.vals
            limit = len(vals) if it.node["key"] in mine.show_all else LIMIT
            kids = [self.item("value", v=v, node=it.node, path=it.path) for v in vals[:limit]]
            if len(vals) > limit:
                kids.append(self.item("more", node=it.node, total=len(vals)))
        it.kids = kids
        return kids

    def row_toggled(self, it, opened: bool) -> None:
        if self.suppress or it is None:
            return
        key = ("f|" + it.file["path"]) if it.kind == "file" else it.node["key"] if it.kind == "node" else None
        if key is None:
            return
        it.opened = opened
        if getattr(it, "forced", False) and it.kind == "node":
            return
        if opened:
            self.ui().open_rows.add(key)
        else:
            self.ui().open_rows.discard(key)
        if opened:
            self.suppress += 1
            for kid in self.children(it):
                self.expand_if_open(kid)
            self.suppress -= 1

    def mark(self, state: str, title: str, on_click):
        done = state == "done"
        b = icon_button(DONE_SYMBOL if done else "exclamationmark.circle.fill",
                        NSColor.systemGreenColor() if done else NSColor.systemOrangeColor(), on_click,
                        "Settled. Click to see or change it." if done else "Issue. Click to see it.",
                        size=DONE_SIZE if done else 12)
        b.setAccessibilityLabel_(f"{'Settled issue' if done else 'Issue'}: {title}")
        return b

    def outline_cell(self, column, it):
        if it.kind == "section":
            if column not in (None, "name"):
                return NSView.alloc().init()  # the sheet name once, not in every column
            return stack([label(it.label, size=11, bold=True, color=NSColor.secondaryLabelColor())], H, insets=(0, 4, 0, 0))
        if it.kind == "more":
            node = it.node
            b = button(f"Show all {it.total}", lambda _b: (self.ui().show_all.add(node["key"]), self.render_outline(True)),
                       style=AppKit.NSBezelStyleInline, small=True)
            return stack([b], H) if column == "name" else NSView.alloc().init()
        if it.kind == "file":
            return self.file_row_cell(column, it)
        if it.kind == "node":
            return self.node_cell(column, it)
        return self.value_cell(column, it)

    def file_row_cell(self, column, it):
        f = it.file
        if column == "name":
            state = self.point_state([q for n in it.nodes for q in n.get("all", [])])
            parts = [self.file_icon(f["kind"]), label(f["name"], cut=5)]
            if state:
                def go(_b, key="f|" + f["path"]):
                    self.ui().open_rows.add(key)
                    self.outline.expandItem_(it)
                parts.append(self.mark(state, f["name"], go))
            else:
                parts.append(done_mark("Nothing unclear in this file"))
            view = stack(parts, H, spacing=5)
            view.setToolTip_(f["path"])
            return view
        if column == "kind":
            columns = sum(1 for n in it.nodes if n["type"] == "column")
            return muted(plural(columns, "column") if columns else "Text", size=12)
        if column == "found":
            return self.centered(muted(str(f["found"]) if f["found"] else "", size=12))
        return NSView.alloc().init()

    @staticmethod
    def centered(view):
        return stack([view], H, align=CENTER_Y, insets=(0, 0, 0, 0)) if view is not None else NSView.alloc().init()

    def node_cell(self, column, it):
        node = it.node
        mine = self.ui()
        col = node.get("col")
        idle = node["type"] == "column" and self.is_idle(col)
        shown = node["label"] or "(no header)"
        if column == "name":
            state = self.point_state(node["all"])
            parts = [label(shown, cut=4, color=NSColor.secondaryLabelColor() if idle else None)]
            if state:
                def go(b):
                    if node["values"]:
                        mine.open_rows.add(node["key"])
                        self.outline.expandItem_(it)
                    if self.point_state(node["own"]):
                        self.open_popover(b, node["own"])
                parts.append(self.mark(state, shown, go))
            view = stack(parts, H, spacing=5)
            view.setToolTip_(shown)
            return view
        if column == "kind":
            return self.kind_cell(node)
        if column == "becomes":
            return muted(node["becomes"], size=12)
        empty = node["type"] == "column" and not node["values"] and col["total_values"] == 0
        if column == "found":
            text = str(len(node["values"])) if node["values"] else "empty" if empty else ""
            view = muted(text, size=12, color=NSColor.tertiaryLabelColor() if empty else NSColor.secondaryLabelColor())
            view.setToolTip_(plural(len(node["values"]), "different value") if node["values"] else
                             "This column has no values in this file" if empty else "")
            return self.centered(view)
        # Replace
        state3 = self.tick_state(node["values"])
        by_tick = node["type"] == "column" and col["decided"] == "ID" and col.get("tick") is True
        if node["type"] == "column" and not empty and (idle or not node["values"] or by_tick):
            def whole(box, ref=col["ref"]):
                box.setEnabled_(False)
                self.set_column(ref, "ID" if box.state() == ON else None, True)
            box = checkbox("", whole, ON if by_tick else OFF)
            box.setAllowsMixedState_(False)
            box.setToolTip_("Every value of this column becomes a code. Untick to keep the column as it is." if by_tick
                            else "Tick to replace every value of this column by a code")
            box.setAccessibilityLabel_(f"Replace every value in {shown}")
            return self.centered(box)
        if not idle and node["values"]:
            def some(box, values=node["values"], st=state3):
                for v in values:
                    if v["f"]["can_keep"] is not False:
                        if st == "all":
                            mine.keep.add(v["f"]["id"])
                        else:
                            mine.keep.discard(v["f"]["id"])
                self.keep_changed()
            box = checkbox("", some, ON if state3 in ("all", "fixed") else MIXED if state3 == "some" else OFF)
            box.setEnabled_(state3 != "fixed")
            box.setToolTip_({"some": "Some of these are kept as written", "none": "All of these are kept as written"}.get(state3, "All of these are replaced"))
            box.setAccessibilityLabel_(f"Replace everything in {shown}")
            return self.centered(box)
        return NSView.alloc().init()

    def kind_cell(self, node):
        if node["type"] != "column":
            return NSView.alloc().init()
        c = node["col"]
        if not c.get("choices"):
            view = muted(c.get("kind_label") or "", size=12)
            view.setToolTip_(c.get("kind_label") or "")
            return view
        popup = CPopUp.alloc().initWithFrame_pullsDown_(NSMakeRect(0, 0, 120, 22), False)
        popup.setControlSize_(AppKit.NSControlSizeSmall)
        popup.setFont_(NSFont.systemFontOfSize_(11))
        popup.setBordered_(False)
        current = c["decided"] if c.get("decided") is not None else c["kind"]
        values = []
        if not any(o["value"] == current for o in c["choices"]):
            popup.addItemWithTitle_(c.get("kind_label") or "")
            values.append(current)
        for o in c["choices"]:
            popup.addItemWithTitle_(o["label"])
            values.append(o["value"])
        if c.get("decided") is not None:
            popup.menu().addItem_(NSMenuItem.separatorItem())
            values.append(None)
            popup.addItemWithTitle_("Let Privatier decide")
            values.append("\0auto")
        at = values.index(current) if current in values else 0
        popup.selectItemAtIndex_(at)
        popup.setAccessibilityLabel_(f"What the column {node['label'] or 'without a header'} counts as")

        def changed(p, ref=c["ref"]):
            chosen = values[p.indexOfSelectedItem()]
            if chosen == current:
                return
            p.setEnabled_(False)
            self.set_column(ref, None if chosen == "\0auto" else chosen)

        wire(popup, changed)
        popup.setTranslatesAutoresizingMaskIntoConstraints_(False)
        return popup

    def value_cell(self, column, it):
        v, node = it.v, it.node
        f = v["f"]
        kept = self.is_kept(f)
        if column == "name":
            state = self.point_state(v["q"])
            parts = [label(f["value"], cut=4, select=True, color=NSColor.secondaryLabelColor() if kept else None)]
            if state:
                parts.append(self.mark(state, f["value"], lambda b, ids=v["q"]: self.open_popover(b, ids)))
            view = stack(parts, H, spacing=5)
            view.setToolTip_(f["value"])
            return view
        if column == "kind":
            return muted("–", size=12)
        if column == "becomes":
            words = "kept as written" if kept else self.places_text(f) if self.is_added(f) else f.get("becomes") or ""
            view = label(words, size=12, color=NSColor.secondaryLabelColor(), mono=not kept and looks_like_code(words),
                         select=True)
            view.setToolTip_(words)
            return view
        if column == "found":
            view = muted(f"{v['count']}×" if v["count"] else "", size=12)
            view.setToolTip_(f"Found {'once' if v['count'] == 1 else str(v['count']) + ' times'} here" if v["count"] else "")
            return self.centered(view)

        def toggled(box, fid=f["id"]):
            if box.state() == ON:
                self.ui().keep.discard(fid)
            else:
                self.ui().keep.add(fid)
            self.keep_changed()

        box = checkbox("", toggled, OFF if kept else ON)
        box.setAllowsMixedState_(False)
        box.setAccessibilityLabel_(f"Replace {f['value']}")
        if f["can_keep"] is False:
            box.setEnabled_(False)
            box.setToolTip_(f.get("keep_reason") or "This is always replaced.")
        return self.centered(box)

    def render_line(self) -> None:
        file = self.ui().file
        row = next((f for f in self.scan["files"] if f["path"] == file), None) if file else None
        items = [f for f in self.scan["findings"] if file in f["files"]] if file else self.scan["findings"]
        kept = sum(1 for f in items if self.is_kept(f))
        replaced = len(items) - kept
        if row:
            line = f"{plural(replaced, 'value')} in this file will be replaced." if replaced else "Nothing in this file will be replaced."
        else:
            files = {name for f in items if not self.is_kept(f) for name in f["files"]}
            line = (f"{plural(replaced, 'value')} in {plural(len(files), 'file')} will be replaced by codes."
                    if replaced else "Nothing will be replaced.")
        if kept:
            line += f" {kept} kept as written."
        self.detail_line.setStringValue_(line)
        self.detail_line.setToolTip_(line)

    def focus_search(self) -> None:
        if self.scan and not self.busy and not self.sheet and self.mode == "copy":
            self.window.makeFirstResponder_(self.filter)

    # ----------------------------------------------------------------------- choices that read the files again
    def keep_changed(self) -> None:
        self.render_outline(True)
        self.render_files()
        self.later("keep", 0.6, self.send_keep)

    def send_keep(self) -> None:
        if self.adding:
            self.later("keep", 0.6, self.send_keep)
            return
        self.runs["keep"] += 1
        mine, pid = self.runs["keep"], self.current
        hide(self.add_error)
        self.runs["refresh"] += 1
        self.work(+1)

        def back(result):
            self.working -= 1
            if mine != self.runs["keep"] or pid != self.current:
                self.render_chrome()
                return
            if failed(result):
                self.render_chrome()
                say(self.add_error, error_of(result), "Your choice could not be saved.")
                return
            self.apply_scan(result, True)

        self.call("Reading your files", self.session.review, sorted(self.ui().keep), list(self.ui().extra), done=back)

    def set_column(self, ref, value, by_tick: bool = False) -> None:
        pid = self.current
        hide(self.add_error)
        self.runs["refresh"] += 1
        self.work(+1)

        def back(result):
            self.working -= 1
            if pid != self.current:
                self.render_chrome()
                return
            if failed(result):
                self.render_chrome()
                self.render_outline(True)
                say(self.add_error, error_of(result), "The column could not be changed.")
                return
            self.apply_scan(result, True)

        self.call("Reading your files", self.session.set_column, list(ref), value, bool(by_tick), done=back)

    # ----------------------------------------------------------------------- the little window at a mark
    def build_popover(self) -> None:
        self.popover = NSPopover.alloc().init()
        self.popover.setBehavior_(AppKit.NSPopoverBehaviorTransient)
        self.pop_delegate = PopoverDelegate.alloc().init()
        self.pop_delegate.c = self
        self.popover.setDelegate_(self.pop_delegate)
        self.pop_vc = NSViewController.alloc().init()
        self.pop_box = stack([], spacing=10, insets=(14, 14, 12, 14))
        fixed_width(self.pop_box, 340)
        self.pop_vc.setView_(self.pop_box)
        self.popover.setContentViewController_(self.pop_vc)

    def open_popover(self, anchor, ids) -> None:
        self.pop_ids = [qid for qid in ids or [] if qid in self.points]
        if not self.pop_ids:
            self.close_popover()
            return
        self.render_popover()
        if self.sync:
            return
        self.popover.showRelativeToRect_ofView_preferredEdge_(anchor.bounds(), anchor, AppKit.NSMinYEdge)

    def render_popover(self) -> None:
        blocks = []
        for qid in self.pop_ids:
            q = self.points[qid]

            def after():
                if all(x in self.ui().answers for x in self.pop_ids):
                    self.close_popover()
                else:
                    self.render_popover()

            blocks.append(stack([label(q["text"], wrap=True, width=312, select=True), self.option_buttons(q, after)], spacing=8))
        blocks.append(muted("Optional. Without an answer this stays apart, never guessed.", size=11, wrap=True, width=312))
        replace_children(self.pop_box, blocks)
        self.popover.setContentSize_(self.pop_box.fittingSize())

    def close_popover(self) -> None:
        if getattr(self, "popover", None) is not None and self.popover.isShown():
            self.popover.performClose_(None)

    def popover_closed(self) -> None:
        if self.outline_pending and self.scan:
            self.outline_pending = False
            self.render_outline(True)

    # ----------------------------------------------------------------------- spot check and the words added
    def render_tokens(self) -> None:
        added = {f["lower"]: f for f in self.scan["findings"] if self.is_added(f)}
        tokens = []
        for term in self.ui().extra:
            found = added.get(term.lower())
            title = term + (f"  ·  {self.places_text(found)}" if found else "")
            b = button(title, lambda _b, t=term: self.change_extra([x for x in self.ui().extra if x != t]),
                       image="xmark.circle.fill", style=AppKit.NSBezelStyleInline, small=True)
            b.setImagePosition_(AppKit.NSImageTrailing)
            b.setToolTip_("Remove")
            b.setAccessibilityLabel_(f"Remove {term}")
            tokens.append(b)
        replace_children(self.tokens, tokens)

    def change_extra(self, nxt) -> None:
        if self.adding:
            return
        self.cancel("keep")
        pid = self.current
        hide(self.add_error)
        self.adding = True
        self.term.setEnabled_(False)
        self.find_button.setEnabled_(False)
        self.runs["refresh"] += 1
        self.work(+1)

        def back(result):
            self.adding = False
            self.term.setEnabled_(True)
            self.find_button.setEnabled_(True)
            self.working -= 1
            if pid != self.current:
                self.render_chrome()
                return
            if failed(result):
                self.render_chrome()
                say(self.add_error, error_of(result), "That did not work.")
                return
            self.ui().extra = list(nxt)
            self.apply_scan(result, True)

        self.call("Reading your files", self.session.review, sorted(self.ui().keep), list(nxt), done=back)

    def spot_say(self, good: bool, words: str) -> None:
        color = NSColor.systemGreenColor() if good else NSColor.systemOrangeColor()
        replace_children(self.spot_result, [
            done_mark() if good else symbol("exclamationmark.circle.fill", 12, color),
            label(words, size=12, color=color, wrap=True, width=380, select=True)])
        show(self.spot_result)

    def add_term(self) -> None:
        if self.adding or not self.scan:
            return
        term = str(self.term.stringValue() or "").strip()
        hide(self.spot_result)
        hide(self.add_error)
        if not term:
            return
        if len(term) < 2:
            say(self.add_error, "Please enter at least 2 characters.", "A little longer, please.")
            return
        if any(t.lower() == term.lower() for t in self.ui().extra):
            self.spot_say(True, f"“{term}” is already replaced everywhere.")
            return
        self.cancel("keep")
        pid = self.current
        self.adding = True
        self.term.setEnabled_(False)
        self.find_button.setEnabled_(False)
        self.runs["refresh"] += 1
        self.work(+1)
        mine = self.ui()

        def back(result):
            self.adding = False
            self.term.setEnabled_(True)
            self.find_button.setEnabled_(True)
            self.working -= 1
            if pid != self.current:
                self.render_chrome()
                return
            if failed(result):
                self.render_chrome()
                say(self.add_error, error_of(result), "That did not work.")
                return
            spot = result.get("spot") or {}
            if spot.get("found"):
                mine.extra = [*mine.extra, term]
                if spot.get("ai_now"):
                    self.ai_switch.setState_(ON)
            self.apply_scan(result, True)
            self.term.setStringValue_("")
            self.window.makeFirstResponder_(self.term)
            if not spot.get("found"):
                self.spot_say(True, f"“{term}” was already replaced. Nothing was missed." if spot.get("already")
                              else f"“{term}” is in none of your files. Good.")
            else:
                again = ("Privatier read all files again, now with the local AI." if spot.get("ai_now")
                         else "All files were read again with the local AI. Look through the other values too." if spot.get("ai_used")
                         else "The local AI is not set up, so look through the other values too.")
                self.spot_say(False, f"“{term}” was still in {plural(spot.get('places', 0), 'place')}. "
                                     f"It is now replaced everywhere. {again}")

        self.call("Looking in every file", self.session.spot_check, sorted(mine.keep), list(mine.extra), term, done=back)

    # ----------------------------------------------------------------------- sheets
    def make_sheet(self, width: float):
        sheet = Sheet.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, width, 300), AppKit.NSWindowStyleMaskTitled, AppKit.NSBackingStoreBuffered, False)
        sheet.on_cancel = self.close_sheet
        sheet.setRestorable_(False)
        return sheet

    def fit_sheet(self, sheet, content, width: float, high: float = 640) -> None:
        content.layoutSubtreeIfNeeded()
        size = content.fittingSize()
        sheet.setContentSize_((width, min(high, max(160, size.height))))

    def open_sheet(self, name: str, sheet) -> None:
        self.close_popover()
        if self.sheet == name:
            return
        self.sheet = name
        self.current_sheet = sheet
        if not self.sync:
            self.window.beginSheet_completionHandler_(sheet, None)

    def close_sheet(self) -> None:
        if self.locked or not self.sheet:
            return
        self.sheet = None
        self.info_level = None
        if self.info_popover.isShown():
            self.info_popover.performClose_(None)
        sheet = self.current_sheet
        self.current_sheet = None
        for field in (self.password, self.password2, self.password_plain):
            field.setStringValue_("")
        if not self.sync:
            self.window.endSheet_(sheet)
            sheet.orderOut_(None)
        if self.scan and not self.busy:
            self.render_toolbar()
            self.render_files()
            self.render_outline(True)

    # The sheet after reading: protection, then the issues.
    def build_setup_sheet(self) -> None:
        width = 660
        self.setup = self.make_sheet(width)
        self.levels_box = stack([], spacing=8)
        self.level_label = label("", bold=True, wrap=True, width=600, select=True)
        self.not_checked = note("warn")
        self.level_error = note("bad")
        self.tables_box = stack([], spacing=4)
        self.lost_intro = muted("", wrap=True, width=600, select=True)
        self.lost_box = stack([], spacing=4)
        self.column_search = CSearch.alloc().init()
        self.column_search.setPlaceholderString_("Search column names")
        wire(self.column_search, lambda f: self.render_columns())
        fixed_width(self.column_search, 260)
        self.column_list = stack([], spacing=2)
        column_scroll = scrolling_stack(self.column_list, border=True)
        column_scroll.heightAnchor().constraintEqualToConstant_(150).setActive_(True)
        fixed_width(column_scroll, 600)
        self.more_box = stack([
            label("Table by table", bold=True), self.tables_box,
            label("What loses detail", bold=True), self.lost_intro, self.lost_box,
            label("Add columns to the check", bold=True),
            muted("Sex, age and all dates are compared automatically. Tick anything else someone could know about a "
                  "patient, such as a rare diagnosis. At level 4, rare values there are blanked too.", wrap=True, width=600),
            self.column_search, column_scroll,
        ], spacing=8)
        self.build_info_popover()
        protection = stack([
            label("Protection", size=17, bold=True),
            muted("How much detail should the copy keep? You can change it later with the Protection button.",
                  wrap=True, width=600),
            self.levels_box, self.level_label, self.not_checked, self.level_error,
        ], spacing=10, insets=(20, 24, 12, 24))
        protection.setCustomSpacing_afterView_(14, self.levels_box)
        self.points_title = label("Issues", size=17, bold=True)
        self.points_intro = muted("Answering is optional. Whatever stays unanswered is kept apart, never guessed.", wrap=True, width=600)
        self.points_list = stack([], spacing=14)
        self.notes_title = label("Good to know", bold=True)
        self.notes_box = stack([], spacing=4)
        points = stack([self.points_title, self.points_intro, self.points_list, self.notes_title, self.notes_box],
                       spacing=10, insets=(20, 24, 12, 24))
        self.setup_stage_protection = scrolling_stack(protection)
        self.setup_stage_points = scrolling_stack(points)
        self.setup_done = button("Done", lambda b: self.close_sheet())
        self.setup_continue = button("Continue to issues", lambda b: self.setup_stage("points"), primary=True)
        self.setup_back = button("Back to protection", lambda b: self.setup_stage("protection"))
        self.setup_done2 = button("Done", lambda b: self.close_sheet(), primary=True)
        self.setup_foot1 = stack([NSView.alloc().init(), self.setup_done, self.setup_continue], H, insets=(10, 20, 16, 20))
        self.setup_foot2 = stack([NSView.alloc().init(), self.setup_back, self.setup_done2], H, insets=(10, 20, 16, 20))
        self.setup_content = stack([self.setup_stage_protection, self.setup_stage_points, self.setup_foot1, self.setup_foot2], spacing=0)
        for v in (self.setup_stage_protection, self.setup_stage_points, self.setup_foot1, self.setup_foot2):
            v.leadingAnchor().constraintEqualToAnchor_(self.setup_content.leadingAnchor()).setActive_(True)
            v.trailingAnchor().constraintEqualToAnchor_(self.setup_content.trailingAnchor()).setActive_(True)
        self.setup_stage_protection.setContentHuggingPriority_forOrientation_(1, V)
        self.setup_stage_points.setContentHuggingPriority_forOrientation_(1, V)
        self.protection_doc = protection
        self.points_doc = points
        self.setup.contentView().addSubview_(self.setup_content)
        pin(self.setup_content, self.setup.contentView())

    # The "i" next to each level: everything about that level, in a small window.
    def build_info_popover(self) -> None:
        self.info_level = None
        self.info_popover = NSPopover.alloc().init()
        self.info_popover.setBehavior_(AppKit.NSPopoverBehaviorTransient)
        self.info_head = stack([], spacing=6)
        self.info_doc = stack([self.info_head, self.more_box], spacing=14, insets=(16, 16, 16, 16))
        fixed_width(self.info_doc, 632)
        self.info_scroll = scrolling_stack(self.info_doc)
        self.info_vc = NSViewController.alloc().init()
        self.info_vc.setView_(self.info_scroll)
        self.info_popover.setContentViewController_(self.info_vc)

    def info_text(self, n: int) -> str:
        """The explanation of one level as plain text, for the tooltip of its "i"."""
        lv = self.scan["levels"][n - 1]
        p = self.preview[str(n)]
        verdict = ("Would pass: " + p["label"]) if p["anonymous"] else p["label"]
        return "\n".join([f"{n} · {lv['name']}", lv["summary"], self.key_text(n), verdict, "Click for more."])

    def key_text(self, n: int) -> str:
        key = ("Key kept: you can put the real values back" if self.scan["levels"][n - 1]["keeps_key"]
               else "No key: nobody can trace the codes back")
        return f"{key} · {self.figure_text(self.preview[str(n)])}"

    def open_info(self, n: int, anchor=None) -> None:
        self.info_level = n
        self.render_info()
        if self.sync or anchor is None:
            return
        self.info_popover.showRelativeToRect_ofView_preferredEdge_(anchor.bounds(), anchor, AppKit.NSMaxXEdge)

    def render_info(self) -> None:
        n = self.info_level
        if n is None or not self.scan:
            return
        lv = self.scan["levels"][n - 1]
        p = self.preview[str(n)]
        verdict = label(("Would pass: " + p["label"]) if p["anonymous"] else p["label"], bold=True, wrap=True, width=600,
                        select=True, color=NSColor.systemGreenColor() if p["anonymous"] else NSColor.systemOrangeColor())
        reasons = list(p["reasons"][:8]) + ([f"and {len(p['reasons']) - 8} more"] if len(p["reasons"]) > 8 else [])
        head = [label(f"{n} · {lv['name']}", size=15, bold=True),
                label(lv["summary"], wrap=True, width=600, select=True),
                muted(self.key_text(n), size=12, wrap=True, width=600, select=True),
                verdict, bullets(reasons, width=600) if reasons else None]
        if p["could_not_check"]:
            head.append(label("Could not check, which does not mean safe: " + "; ".join(
                f"{t['title']} ({t['reason']})" for t in p["could_not_check"]), wrap=True, width=600, select=True,
                color=NSColor.systemOrangeColor()))
        replace_children(self.info_head, head)
        self.render_details(n, p)
        self.info_doc.layoutSubtreeIfNeeded()
        self.info_popover.setContentSize_((632, min(560, self.info_doc.fittingSize().height)))

    def fit_setup(self) -> None:
        doc = self.protection_doc if not self.setup_stage_protection.isHidden() else self.points_doc
        doc.layoutSubtreeIfNeeded()
        height = doc.fittingSize().height + 60
        self.setup.setContentSize_((660, min(640, max(220, height))))

    def setup_stage(self, which: str) -> None:
        protection = which == "protection"
        show(self.setup_stage_protection, protection)
        show(self.setup_foot1, protection)
        show(self.setup_stage_points, not protection)
        show(self.setup_foot2, not protection)
        self.setup_continue.setKeyEquivalent_("\r" if protection and self.points else "")
        self.setup_done.setKeyEquivalent_("\r" if protection and not self.points else "")
        self.setup_done2.setKeyEquivalent_("" if protection else "\r")
        self.fit_setup()

    def open_setup(self, step: str) -> None:
        self.info_level = None
        self.column_search.setStringValue_("")
        hide(self.level_error)
        self.build_cards()
        self.render_columns()
        self.render_level()
        self.render_points()
        self.setup_stage(step)
        self.open_sheet("setup", self.setup)

    def build_cards(self) -> None:
        cards = []
        self.level_radios = {}
        self.level_infos = {}
        for lv in self.scan["levels"]:
            n = lv["number"]
            radio = button("", lambda b, n=n: self.set_level(n))
            radio.setButtonType_(RADIO)
            title = AppKit.NSMutableAttributedString.alloc().initWithString_attributes_(
                f"{n} · {lv['name']}", {AppKit.NSFontAttributeName: NSFont.systemFontOfSize_weight_(13, AppKit.NSFontWeightSemibold)})
            if n == 1:
                title.appendAttributedString_(AppKit.NSAttributedString.alloc().initWithString_attributes_(
                    "   (recommended)", {AppKit.NSFontAttributeName: NSFont.systemFontOfSize_(11),
                                      AppKit.NSForegroundColorAttributeName: NSColor.tertiaryLabelColor()}))
            radio.setAttributedTitle_(title)
            fixed_width(radio, 250)
            info = icon_button("info.circle", NSColor.secondaryLabelColor(), lambda b, n=n: self.open_info(n, b),
                               f"About level {n}", size=13)
            info.setAccessibilityLabel_(f"More about level {n}, {lv['name']}")
            self.level_radios[n] = radio
            self.level_infos[n] = info
            cards.append(stack([radio, muted(LEVEL_SHORT.get(n, lv["summary"]), size=12), NSView.alloc().init(), info],
                               H, spacing=8))
        replace_children(self.levels_box, cards)
        for row in cards:
            row.trailingAnchor().constraintEqualToAnchor_(self.levels_box.trailingAnchor()).setActive_(True)

    def set_level(self, number: int) -> None:
        self.ui().level = number
        self.index_points()
        self.render_level()
        self.render_points()
        self.render_toolbar()

    @staticmethod
    def figure_text(p) -> str:
        if not p["worst"]:
            return "no number: no sex, age or date columns left to compare"
        pct = p["worst"]["percent"]
        return f"{pct:.{1 if 0 < pct < 10 else 0}f}% of {p['worst']['unit']} can still be singled out"

    def render_level(self) -> None:
        lv = self.level()
        p = self.preview[str(lv["number"])]
        for n, radio in self.level_radios.items():
            radio.setState_(ON if n == lv["number"] else OFF)
            self.level_infos[n].setToolTip_(self.info_text(n))
        self.level_label.setStringValue_(("Would pass: " + p["label"]) if p["anonymous"] else p["label"])
        self.level_label.setTextColor_(NSColor.systemGreenColor() if p["anonymous"] else NSColor.systemOrangeColor())
        say(self.not_checked, "Could not check, which does not mean safe: " + "; ".join(
            f"{t['title']} ({t['reason']})" for t in p["could_not_check"]) if p["could_not_check"] else "")
        more = len(self.points) > 0
        show(self.setup_continue, more)
        if not self.setup_stage_protection.isHidden():
            self.setup_continue.setKeyEquivalent_("\r" if more else "")
            self.setup_done.setKeyEquivalent_("" if more else "\r")
        if self.info_level is not None:
            self.render_info()
        self.fit_setup()

    def render_details(self, n: int, p) -> None:
        rows = []
        for t in p["tables"]:
            if t["status"] == "checked":
                rows.append([t["title"], f"{t['singled_out']} of {t['total']} {t['unit']} ({t['percent']}%)",
                             f"{t['in_small_group']} ({t['percent_small']}%)", ", ".join(t["characteristics"])])
            else:
                rows.append([t["title"], f"Could not check: {t['reason']}" if t["status"] == "could_not_check" else "Nothing left to compare", "", ""])
        replace_children(self.tables_box, [grid(rows, ["Table", "Singled out", "In a group under 5", "Compared"])] if rows else [muted("No tables.")])
        self.render_lost(n, p)

    def render_lost(self, lv: int, p) -> None:
        columns = len(p["lost"])
        extras = [f"At level {lv}, {plural(columns, 'column')} lose{'s' if columns == 1 else ''} detail." if columns
                  else f"At level {lv}, no column loses detail."]
        if p["blanked_rows"]:
            extras.append(f"Details will be blanked in {plural(p['blanked_rows'], 'row')} that would still stand out.")
        if p["left_out"]:
            extras.append(f"{plural(len(p['left_out']), 'file')} will be left out: {', '.join(p['left_out'][:5])}"
                          f"{' and others' if len(p['left_out']) > 5 else ''}.")
        if not columns and len(extras) == 1 and lv == 1:
            extras.append("Every other cell comes out exactly as it went in. Birth dates become the year, as always.")
        self.lost_intro.setStringValue_(" ".join(extras))
        any_text = any(item["free_text"] for item in p["lost"])
        rows = []
        for item in p["lost"]:
            row = [item["header"], item["table"], item["change"]]
            if any_text:
                if item["free_text"]:
                    def keep(box, ref=item["ref"]):
                        mine = self.ui()
                        if box.state() == ON:
                            mine.kept = [*mine.kept, ref]
                        else:
                            mine.kept = [r for r in mine.kept if ref_key(r) != ref_key(ref)]
                        self.refresh()
                    box = checkbox("", keep, ON if any(ref_key(r) == ref_key(item["ref"]) for r in self.ui().kept) else OFF)
                    box.setAllowsMixedState_(False)
                    box.setToolTip_("This column is not free text: keep it. The result will then not get the strongest label.")
                    row.append(box)
                else:
                    row.append(label(""))
            rows.append(row)
        header = ["Column", "Table", "What happens"] + (["Keep?"] if any_text else [])
        replace_children(self.lost_box, [grid(rows, header)] if rows else [])

    def render_columns(self) -> None:
        term = str(self.column_search.stringValue() or "").strip().lower()
        mine = self.ui()
        ticked = {ref_key(r) for r in mine.ticked}
        rows = []
        for c in self.scan["columns"]:
            key = ref_key(c["ref"])
            if term and term not in c["header"].lower() and key not in ticked:
                continue
            if len(rows) >= 300:
                break

            def tick(box, ref=c["ref"]):
                if box.state() == ON:
                    mine.ticked = [*mine.ticked, ref]
                else:
                    mine.ticked = [r for r in mine.ticked if ref_key(r) != ref_key(ref)]
                self.refresh()

            box = checkbox(f"{c['header']}   {c['table']}", tick, ON if key in ticked else OFF)
            box.setAllowsMixedState_(False)
            rows.append(box)
        replace_children(self.column_list, rows or [muted("No column with this name.")])

    def refresh(self) -> None:
        self.runs["refresh"] += 1
        mine, pid = self.runs["refresh"], self.current
        hide(self.level_error)
        u = self.ui()

        def back(result):
            if mine != self.runs["refresh"] or pid != self.current:
                return
            if failed(result):
                say(self.level_error, error_of(result), "The numbers could not be updated.")
                return
            self.preview = result
            if self.sheet == "setup":
                self.render_level()
            if not self.busy:
                self.render_toolbar()

        self.call("Working out the numbers", self.session.preview, dict(u.answers), list(u.ticked), list(u.kept), done=back)

    def render_points(self) -> None:
        blocks = []
        for q in self.points.values():
            done = q["id"] in self.ui().answers
            where = ", ".join((q["files"] or [])[:3]) + (f" and {len(q['files']) - 3} more" if len(q["files"] or []) > 3 else "")
            body = stack([muted(where, size=11, select=True) if where else None,
                          label(q["text"], wrap=True, width=560, select=True),
                          self.option_buttons(q, self.render_points)], spacing=5)
            mark = done_mark() if done else symbol("exclamationmark.circle.fill", 13, NSColor.systemOrangeColor())
            fixed_width(mark, 16)  # the text beside it stays put when an issue is settled
            blocks.append(stack([mark, body], H, spacing=10, align=TOP))
        notes = self.all_notes()
        has = bool(self.points)
        self.points_title.setStringValue_("Issues" if has else "Good to know")
        show(self.points_intro, has)
        replace_children(self.points_list, blocks)
        show(self.points_list, has)
        show(self.notes_title, has and bool(notes))
        replace_children(self.notes_box, [label("•  " + n, wrap=True, width=600, select=True) for n in notes])
        show(self.notes_box, bool(notes))
        if self.sheet == "setup" and self.setup_stage_protection.isHidden():
            self.fit_setup()

    # The copy sheet: password, working, result.
    def build_copy_sheet(self) -> None:
        width = 500
        self.copy_sheet = self.make_sheet(width)
        self.copy_title = label("", size=17, bold=True, wrap=True, width=450)
        self.copy_note = muted("", wrap=True, width=450)
        self.password = CSecure.alloc().init()
        self.password.setPlaceholderString_("Password")
        self.password_plain = CField.alloc().init()
        self.password_plain.setPlaceholderString_("Password")
        hide(self.password_plain)
        self.password2 = CSecure.alloc().init()
        self.password2.setPlaceholderString_("Repeat password")
        for f in (self.password, self.password_plain, self.password2):
            fixed_width(f, 300)
            f.setTranslatesAutoresizingMaskIntoConstraints_(False)
        self.eye = icon_button("eye", NSColor.secondaryLabelColor(), lambda b: self.show_passwords(not self.password.isHidden() and True), "Show the password")
        self.copy_fields = stack([stack([self.password, self.password_plain, self.eye], H, spacing=6), self.password2], spacing=8)
        self.copy_line = label("", wrap=True, width=450, select=True)
        self.copy_error = note("bad")
        form = stack([self.copy_title, self.copy_note, self.copy_fields, self.copy_line,
                      muted("The copy is written to the folder Privatier inside this project.", wrap=True, width=450),
                      self.copy_error,
                      stack([NSView.alloc().init(), button("Cancel", lambda b: self.close_sheet()),
                             button("Make copy", lambda b: self.copy_go(), primary=True)], H)],
                     spacing=10, insets=(20, 24, 18, 24))
        form.arrangedSubviews()[-1].widthAnchor().constraintEqualToConstant_(width - 48).setActive_(True)
        self.copy_head, self.copy_sub = label("", bold=True), muted("", size=12)
        self.status_labels.append((self.copy_head, self.copy_sub))
        working = stack([label("Making the copy", size=17, bold=True),
                         stack([self.spinner(), stack([self.copy_head, self.copy_sub], spacing=2)], H, spacing=12)],
                        spacing=14, insets=(20, 24, 24, 24))
        self.done_label = label("", bold=True, wrap=True, width=450, select=True)
        self.done_reasons = stack([], spacing=4)
        self.done_errors, self.done_left_out = note("bad"), note("warn")
        self.done_kept = muted("", wrap=True, width=450)
        self.done_notes = stack([], spacing=4)
        self.done_where = label("", mono=True, select=True, cut=5)
        self.next_restore = label("3.  Later, switch to Restore at the top to put the real values back into the results.", wrap=True, width=450)
        self.done_tables = stack([], spacing=4)
        self.done_key = muted("", size=11, select=True, wrap=True, width=450)
        self.done_more = button("Details", lambda b: (show(self.done_details, b.state() == ON), self.fit_copy()),
                                style=AppKit.NSBezelStyleDisclosure)
        self.done_more.setButtonType_(TOGGLE)
        self.done_more.setTitle_("")
        self.done_details = stack([muted("Measured on the files as written.", size=11), self.done_tables, self.done_key], spacing=6)
        hide(self.done_details)
        self.finder_button = button("Show in Finder", lambda b: self.show_in_finder(self.output), primary=True)
        result = stack([
            label("The copy is finished", size=17, bold=True), self.done_errors, self.done_left_out,
            label("What to do next", bold=True),
            label("1.  Look through the copy before you upload it. Automatic detection is never perfect.", wrap=True, width=450),
            label("2.  Upload files from the copy to your AI tool, never the key.", wrap=True, width=450),
            self.next_restore,
            muted("The copy, inside this project", size=11), self.done_where,
            label("Result of the check", bold=True), self.done_label, self.done_reasons, self.done_kept, self.done_notes,
            stack([self.done_more, muted("Details", size=12)], H, spacing=2), self.done_details,
            stack([NSView.alloc().init(), button("Done", lambda b: self.close_sheet()), self.finder_button], H),
        ], spacing=8, insets=(20, 24, 18, 24))
        result.arrangedSubviews()[-1].widthAnchor().constraintEqualToConstant_(width - 48).setActive_(True)
        self.copy_form, self.copy_working, self.copy_result = form, working, scrolling_stack(result)
        self.copy_result_doc = result
        self.copy_content = stack([form, working, self.copy_result], spacing=0)
        for v in (form, working, self.copy_result):
            v.leadingAnchor().constraintEqualToAnchor_(self.copy_content.leadingAnchor()).setActive_(True)
            v.trailingAnchor().constraintEqualToAnchor_(self.copy_content.trailingAnchor()).setActive_(True)
        self.copy_sheet.contentView().addSubview_(self.copy_content)
        pin(self.copy_content, self.copy_sheet.contentView())

    def copy_stage(self, which: str) -> None:
        show(self.copy_form, which == "form")
        show(self.copy_working, which == "working")
        show(self.copy_result, which == "result")
        self.fit_copy()

    def fit_copy(self) -> None:
        if not self.copy_result.isHidden():
            self.copy_result_doc.layoutSubtreeIfNeeded()
            height = self.copy_result_doc.fittingSize().height
        else:
            view = self.copy_form if not self.copy_form.isHidden() else self.copy_working
            view.layoutSubtreeIfNeeded()
            height = view.fittingSize().height
        self.copy_sheet.setContentSize_((500, min(640, max(150, height))))

    def show_passwords(self, plain: bool) -> None:
        if plain:
            self.password_plain.setStringValue_(self.password.stringValue())
        else:
            self.password.setStringValue_(self.password_plain.stringValue())
        show(self.password_plain, plain)
        show(self.password, not plain)
        img = NSImage.imageWithSystemSymbolName_accessibilityDescription_("eye.slash" if plain else "eye", None)
        self.eye.setImage_(img)
        self.eye.setToolTip_("Hide the password" if plain else "Show the password")
        self.eye.fn = lambda b: self.show_passwords(not plain)

    def typed_password(self) -> str:
        return str((self.password_plain if not self.password_plain.isHidden() else self.password).stringValue() or "")

    def open_copy(self) -> None:
        if not self.scan or self.busy or self.working:
            return
        lv = self.level()
        known = self.scan["has_key"]
        self.copy_title.setStringValue_("Make the copy without a key?" if not lv["keeps_key"] else
                                        "Enter the password of your key" if known else "Choose a password for your key")
        self.copy_note.setStringValue_(
            "No key is kept at this level, so nobody, including you, can trace these codes back. Your originals stay where they are."
            if not lv["keeps_key"] else
            "This folder already has a key. Enter its password, so that the same patients keep the same codes." if known else
            "Choose a password for the key file. Without it the codes cannot be traced back, and it cannot be recovered.")
        show(self.copy_fields, lv["keeps_key"])
        show(self.password2, not known)
        for field in (self.password, self.password2, self.password_plain):
            field.setStringValue_("")
        self.show_passwords(False)
        parts = [f"Level {lv['number']} · {lv['name']}"]
        kept = self.kept_count()
        if kept:
            parts.append(f"{plural(kept, 'value')} kept as written")
        if self.ui().extra:
            parts.append(f"{plural(len(self.ui().extra), 'word')} added by you")
        waiting = self.unanswered()
        if waiting:
            parts.append(f"{plural(waiting, 'issue')} not settled: what is unclear stays apart")
        self.copy_line.setStringValue_(" · ".join(parts) + ".")
        hide(self.copy_error)
        self.copy_stage("form")
        self.open_sheet("copy", self.copy_sheet)
        if lv["keeps_key"] and not self.sync:
            self.copy_sheet.makeFirstResponder_(self.password)

    def copy_go(self) -> None:
        lv = self.level()
        mine = self.ui()
        password = ""
        if lv["keeps_key"]:
            password = self.typed_password()
            if len(password) < 8:
                say(self.copy_error, "Please use a password of at least 8 characters.", "A little longer, please.")
                return
            if not self.scan["has_key"] and password != str(self.password2.stringValue() or ""):
                say(self.copy_error, "The two passwords do not match.", "Please check the password.")
                return
        self.copy_stage("working")
        self.locked = True
        self.render_chrome()

        def back(result):
            self.locked = False
            for field in (self.password, self.password2, self.password_plain):
                field.setStringValue_("")
            self.render_chrome()
            if failed(result):
                self.copy_stage("form")
                say(self.copy_error, error_of(result), "The copy was not made.")
                return
            if result.get("key_dir"):
                self.scan["has_key"] = True
            self.build_done(result)
            self.copy_stage("result")

        self.call("Writing the copy and checking it", self.session.export, mine.level, password, dict(mine.answers),
                  list(mine.ticked), list(mine.kept), sorted(mine.keep), list(mine.extra), done=back)

    @staticmethod
    def file_list(items) -> str:
        return "; ".join(f"{s['file']} ({s['reason']})" for s in items)

    def build_done(self, r) -> None:
        self.output = r["output"]
        self.done_label.setStringValue_(r["label"])
        self.done_label.setTextColor_(NSColor.systemGreenColor() if r["anonymous"] else NSColor.systemOrangeColor())
        replace_children(self.done_reasons, [label("•  " + x, wrap=True, width=450, select=True) for x in r["reasons"]])
        rows = []
        for t in r["tables"]:
            if t["status"] == "checked":
                rows.append([t["title"], f"{t['singled_out']} of {t['total']} {t['unit']} ({t['percent']}%)",
                             f"{t['in_small_group']} ({t['percent_small']}%)"])
            else:
                rows.append([t["title"], f"Could not check: {t['reason']}" if t["status"] == "could_not_check" else "Nothing left to compare", ""])
        replace_children(self.done_tables, [grid(rows, ["Table", "Singled out", "In a group under 5"])] if rows else [])
        kept = r.get("kept") or 0
        say(self.done_kept, f"{plural(kept, 'value')} {'was' if kept == 1 else 'were'} kept as written, as you chose." if kept else "")
        say(self.done_left_out, f"Left out of the copy: {self.file_list(r['skipped'])}" if r["skipped"] else "")
        say(self.done_errors, f"Not in the copy: {self.file_list(r['errors'])}" if r["errors"] else "")
        replace_children(self.done_notes, [muted("•  " + n, wrap=True, width=450, select=True) for n in r["notes"]])
        self.done_where.setStringValue_(f"Privatier/{r['output_name']}" if r.get("output_name") else r["output"])
        self.done_where.setToolTip_(r["output"])
        show(self.next_restore, bool(r.get("key_dir")))
        self.done_key.setStringValue_("Key and log, when kept: " + (r.get("key_dir") or "none at this level"))
        self.done_more.setState_(OFF)
        hide(self.done_details)

    def show_in_finder(self, path: str) -> None:
        if path and not self.sync:
            NSWorkspace.sharedWorkspace().activateFileViewerSelectingURLs_([NSURL.fileURLWithPath_(str(path))])

    # ----------------------------------------------------------------------- restore: its own view, not a sheet
    def build_restore(self):
        width = 520
        view = NSView.alloc().init()
        nokey = stack([
            label("Put the real values back", size=17, bold=True),
            label("This project has no key yet, so there is nothing to put back.", wrap=True, width=width),
            muted("A key is made when you make a copy at level 1 or 2. With it, Privatier can put the real values back "
                  "into results the AI gave you.", wrap=True, width=width),
            button("Back to Make a copy", lambda b: self.set_mode("copy"), primary=True),
        ], spacing=10)
        self.drop_zone = NSBox.alloc().init()
        self.drop_zone.setBoxType_(AppKit.NSBoxCustom)
        self.drop_zone.setBorderColor_(NSColor.separatorColor())
        self.drop_zone.setBorderWidth_(1)
        self.drop_zone.setCornerRadius_(8)
        self.drop_zone.setTitlePosition_(AppKit.NSNoTitle)
        zone = stack([symbol("arrow.down.doc", 22, NSColor.secondaryLabelColor()),
                      muted("Drop the results here: a folder or files"),
                      stack([button("Choose a folder…", lambda b: self.choose_results("folder")),
                             button("Choose files…", lambda b: self.choose_results("files"))], H)],
                     spacing=8, align=CENTER_X, insets=(16, 16, 16, 16))
        self.drop_zone.contentView().addSubview_(zone)
        pin(zone, self.drop_zone.contentView())
        fixed_width(self.drop_zone, width)
        self.restore_name = label("", bold=True, select=True, cut=5)
        self.restore_count = muted("", size=11)
        self.restore_chosen = stack([symbol("folder", 16, NSColor.controlAccentColor()),
                                     stack([self.restore_name, self.restore_count], spacing=2), NSView.alloc().init(),
                                     button("Change", lambda b: self.restore_change())], H, spacing=10)
        fixed_width(self.restore_chosen, width)
        self.restore_password = CSecure.alloc().init()
        self.restore_password.setPlaceholderString_("Password of this project's key")
        wire(self.restore_password, lambda f: self.restore_go())
        fixed_width(self.restore_password, 300)
        self.restore_error = note("bad")
        self.restore_go_button = button("Restore", lambda b: self.restore_go(), primary=True)
        form = stack([
            label("Put the real values back", size=17, bold=True),
            muted("Into results the AI gave you, using the key of this project and its password.", wrap=True, width=width),
            self.drop_zone, self.restore_chosen, self.restore_password, self.restore_error,
            stack([NSView.alloc().init(), button("Clear", lambda b: self.open_restore()), self.restore_go_button], H),
        ], spacing=12)
        form.arrangedSubviews()[-1].widthAnchor().constraintEqualToConstant_(width).setActive_(True)
        self.restore_head, self.restore_sub = label("", bold=True), muted("", size=12)
        self.status_labels.append((self.restore_head, self.restore_sub))
        working = stack([label("Putting the real values back", size=17, bold=True),
                         stack([self.spinner(), stack([self.restore_head, self.restore_sub], spacing=2)], H, spacing=12)], spacing=14)
        self.restored_counts = stack([], spacing=4)
        self.restored_errors, self.restored_unknown, self.restored_skipped = note("bad"), note("warn"), note("warn")
        self.restored_output = label("", mono=True, select=True, cut=5)
        result = stack([
            label("The real values are back", size=17, bold=True), self.restored_counts,
            self.restored_errors, self.restored_unknown, self.restored_skipped,
            label("What to do next", bold=True),
            label("1.  These files hold real patient data again. Keep them on this computer and do not upload them.", wrap=True, width=width),
            label("2.  Open the restored files and check a few values.", wrap=True, width=width),
            muted("The restored files", size=11), self.restored_output,
            stack([NSView.alloc().init(), button("Done", lambda b: self.open_restore()),
                   button("Show in Finder", lambda b: self.show_in_finder(self.restore["output"]), primary=True)], H),
        ], spacing=8)
        result.arrangedSubviews()[-1].widthAnchor().constraintEqualToConstant_(width).setActive_(True)
        self.restore_stages = {"nokey": nokey, "form": form, "working": working, "result": result}
        for stage_view in self.restore_stages.values():
            view.addSubview_(stage_view)
            stage_view.centerXAnchor().constraintEqualToAnchor_(view.centerXAnchor()).setActive_(True)
            stage_view.topAnchor().constraintEqualToAnchor_constant_(view.topAnchor(), 48).setActive_(True)
            fixed_width(stage_view, width)
            hide(stage_view)
        return view

    def restore_stage(self, which: str) -> None:
        for name, v in self.restore_stages.items():
            show(v, name == which)
        self.restore_at = which

    def render_restore(self) -> None:
        r = self.restore
        show(self.drop_zone, not r["paths"])
        show(self.restore_chosen, bool(r["paths"]))
        if r["info"]:
            self.restore_name.setStringValue_(r["info"]["name"])
            self.restore_count.setStringValue_(plural(r["info"]["files"], "file"))
        self.restore_go_button.setEnabled_(bool(r["paths"]))

    def open_restore(self) -> None:
        if self.locked:
            return
        if not self.scan or not self.scan["has_key"]:
            self.restore_stage("nokey")
            return
        self.restore = {"paths": [], "info": None, "output": ""}
        self.restore_password.setStringValue_("")
        hide(self.restore_error)
        self.render_restore()
        self.restore_stage("form")

    def set_mode(self, mode: str) -> None:
        if self.mode == mode or self.locked or not self.scan or self.busy or self.sheet:
            self.render_chrome()
            return
        self.close_popover()
        self.mode = mode
        if mode == "restore":
            self.open_restore()
        self.render_chrome()

    def restore_form_open(self) -> bool:
        return self.mode == "restore" and not self.sheet and getattr(self, "restore_at", "") == "form"

    def set_restore_paths(self, paths) -> None:
        hide(self.restore_error)
        info = _safely(self.session.restore_info, paths)
        if failed(info):
            say(self.restore_error, error_of(info), "These results could not be read.")
            return
        self.restore["paths"] = list(paths)
        self.restore["info"] = info
        self.render_restore()
        if not self.sync:
            self.window.makeFirstResponder_(self.restore_password)

    def choose_results(self, kind: str) -> None:
        panel = NSOpenPanel.openPanel()
        panel.setCanChooseFiles_(kind != "folder")
        panel.setCanChooseDirectories_(kind == "folder")
        panel.setAllowsMultipleSelection_(kind != "folder")
        panel.setPrompt_("Choose")

        def chosen(code):
            if code == AppKit.NSModalResponseOK:
                self.set_restore_paths([str(u.path()) for u in panel.URLs()])

        panel.beginSheetModalForWindow_completionHandler_(self.window, chosen)

    def restore_change(self) -> None:
        self.restore["paths"], self.restore["info"] = [], None
        hide(self.restore_error)
        self.render_restore()

    def restore_go(self) -> None:
        r = self.restore
        password = str(self.restore_password.stringValue() or "")
        if not r["paths"]:
            return
        if not password:
            say(self.restore_error, "Please enter the password of the key.", "Nothing was restored.")
            return
        hide(self.restore_error)
        self.restore_stage("working")
        self.locked = True
        self.render_chrome()

        def back(result):
            self.locked = False
            self.restore_password.setStringValue_("")
            self.render_chrome()
            if failed(result):
                self.restore_stage("form")
                say(self.restore_error, error_of(result), "Nothing was restored.")
                return
            r["output"] = result["output"]
            lines = []
            for n, one, many in ((result["restored"], "file restored", "files restored"),
                                 (result["values"], "code replaced by its real value", "codes replaced by their real values"),
                                 (result["unknown"], "code not in this key", "codes not in this key")):
                lines.append(stack([label(str(n), bold=True), label(one if n == 1 else many)], H, spacing=8))
            replace_children(self.restored_counts, lines)
            u = result["unknown"]
            say(self.restored_unknown, f"{plural(u, 'code')} {'is' if u == 1 else 'are'} not in this key and stayed as "
                                       f"{'it is' if u == 1 else 'they are'}." if u else "")
            say(self.restored_skipped, f"Left out: {self.file_list(result['skipped'])}" if result["skipped"] else "")
            say(self.restored_errors, f"Not restored: {self.file_list(result['errors'])}" if result["errors"] else "")
            self.restored_output.setStringValue_(result["output"])
            self.restored_output.setToolTip_(result["output"])
            self.restore_stage("result")

        self.call("Putting the real values back", self.session.restore, list(r["paths"]), password, done=back)

    # ----------------------------------------------------------------------- dropping
    def drop_words(self) -> str:
        if self.restore_form_open():
            return "Drop the results here"
        if self.busy or self.sheet or self.locked:
            return ""
        return "Drop a folder to add it as a project"

    def drag_enter(self) -> int:
        words = self.drop_words()
        if not words:
            return AppKit.NSDragOperationNone
        self.drop_text.setStringValue_(words)
        show(self.dropover)
        return AppKit.NSDragOperationCopy

    def drag_leave(self) -> None:
        hide(self.dropover)

    def dropped(self, paths) -> None:
        hide(self.dropover)
        if not self.drop_words() or not paths:
            return
        if self.restore_form_open():
            self.set_restore_paths(paths)
        else:
            self.add_project(paths)


# =============================================================================== menus and starting
def _menu(app_delegate) -> NSMenu:
    bar = NSMenu.alloc().init()

    def submenu(title, items):
        top = NSMenuItem.alloc().init()
        menu = NSMenu.alloc().initWithTitle_(title)
        for entry in items:
            if entry is None:
                menu.addItem_(NSMenuItem.separatorItem())
                continue
            name, action, key, target = entry
            item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(name, action, key)
            if target is not None:
                item.setTarget_(target)
            menu.addItem_(item)
        top.setSubmenu_(menu)
        bar.addItem_(top)

    submenu("Privatier", [("About Privatier", "showAbout:", "", app_delegate), None,
                          ("Hide Privatier", "hide:", "h", None), None, ("Quit Privatier", "terminate:", "q", None)])
    submenu("File", [("Add Folder…", "addFolder:", "o", app_delegate), ("Remove from List…", "removeProject:", "", app_delegate),
                     None, ("Close Window", "performClose:", "w", None)])
    submenu("Edit", [("Undo", "undo:", "z", None), ("Redo", "redo:", "Z", None), None, ("Cut", "cut:", "x", None),
                     ("Copy", "copy:", "c", None), ("Paste", "paste:", "v", None), ("Select All", "selectAll:", "a", None),
                     None, ("Find", "find:", "f", app_delegate)])
    submenu("Window", [("Minimize", "performMiniaturize:", "m", None), ("Zoom", "performZoom:", "", None)])
    return bar


def main() -> None:
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)
    controller = Controller()
    controller.window.setFrameAutosaveName_("PrivatierWindow")  # where the window was: its size and place only
    delegate = AppDelegate.alloc().init()
    delegate.c = controller
    app.setDelegate_(delegate)
    app.setMainMenu_(_menu(delegate))
    app.activateIgnoringOtherApps_(True)
    AppHelper.runEventLoop()


def window_test() -> int:
    """Opens the real window for a few seconds and checks it. Prints verdicts only."""
    from Foundation import NSDate, NSRunLoop

    seen: dict = {}
    try:
        app = NSApplication.sharedApplication()
        app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)
        controller = Controller()
        delegate = AppDelegate.alloc().init()
        delegate.c = controller
        app.setDelegate_(delegate)
        app.setMainMenu_(_menu(delegate))
        app.finishLaunching()
        controller.start()
        NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(3))
        seen["visible"] = bool(controller.window.isVisible())
        seen["started"] = controller.started
        seen["shows"] = not controller.blank.isHidden() or not controller.panes.isHidden()
        seen["toolbar"] = len(controller.toolbar.items()) >= 2
        controller.window.close()
    except Exception as exc:
        seen["error"] = type(exc).__name__
    checks = [
        ("the window opened", seen.get("visible") is True),
        ("the window talks to the engine", seen.get("started") is True),
        ("the window shows its content", seen.get("shows") is True),
        ("the toolbar is there", seen.get("toolbar") is True),
    ]
    for text, good in checks:
        print(f"[{'ok' if good else 'FAIL'}] window: {text}")
    if "error" in seen:
        print(f"[info] window: {seen['error']}")
    passed = all(good for _, good in checks)
    print("WINDOW TEST PASSED" if passed else "WINDOW TEST FAILED")
    return 0 if passed else 1
