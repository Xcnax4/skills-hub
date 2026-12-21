"""
ssm_lib.py — Sheet Set Manager & View Automation Engine (Standalone).

Part of: auto-cad-sheetsetlistjourney-view
A self-contained Windows desktop automation engine for AutoCAD Sheet Set
Manager (SSM) and View Management. Demonstrates hybrid driver architecture
(UI Automation + native Win32 + Computer Vision pixel scanning + Command injection)
to reliably drive complex desktop applications.

Requires: Python 3.11+, uiautomation, Pillow.
Targets English AutoCAD UI surface.
"""

from __future__ import annotations

import ctypes
import json
import math
import random
import subprocess
import time
from ctypes import wintypes
from pathlib import Path

import uiautomation as auto


# =========================================================================
# State Management
# =========================================================================

class State:
    """Session state shared across a journey execution."""

    def __init__(self):
        self.last_sheet_set_name: str | None = None
        self.last_sheet_title: str | None = None
        self.new_sheet_titles: list[str] = []
        self.new_sheet_target_subsets: dict[str, str] = {}
        self.view_names: list[str] = []
        self.reorder_decisions: list[dict] = []
        self.captured_paths: dict[str, dict] = {}
        self.sheet_list_orders: dict[str, list] = {}
        self._used_names: dict[str, set] = {"view": set(), "set": set(), "sheet": set()}


_NAME_POOL = [
    "alpha", "beta", "gamma", "delta", "echo", "foxtrot", "golf",
    "hotel", "india", "juliet", "kilo", "lima", "mike", "november",
    "oscar", "papa", "quebec", "romeo", "sierra", "tango", "uniform",
    "victor", "whiskey", "xray", "yankee", "zulu",
]


def _rand_name(state: State, kind: str) -> str:
    """NATO word + 2-digit suffix, deduplicated within process per kind."""
    for _ in range(200):
        name = f"{random.choice(_NAME_POOL)}{random.randint(1, 99):02d}"
        if name not in state._used_names[kind]:
            state._used_names[kind].add(name)
            return name
    return f"{random.choice(_NAME_POOL)}{random.randint(1, 99):02d}"


def ascii_safe(s) -> str:
    """Sanitizes string for CP1252 / standard console output streams."""
    return str(s).encode("ascii", errors="replace").decode("ascii")


# =========================================================================
# Process & Window Management (Win32 API)
# =========================================================================

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def _pid_is_acad(pid: int) -> bool:
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return False
    try:
        buf = ctypes.create_unicode_buffer(260)
        size = wintypes.DWORD(260)
        ok = kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
        return bool(ok) and buf.value.lower().endswith("\\acad.exe")
    finally:
        kernel32.CloseHandle(handle)


def find_acad_hwnds() -> list:
    """Find all top-level windows owned by acad.exe process (excludes text window)."""
    user32 = ctypes.windll.user32
    hwnds = []

    def _callback(hwnd, _lparam):
        length = user32.GetWindowTextLengthW(hwnd)
        if length > 0:
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if not _pid_is_acad(pid.value):
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            if "Text Window" not in buf.value:
                hwnds.append(hwnd)
        return True

    enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_int, ctypes.c_int)
    user32.EnumWindows(enum_proc(_callback), 0)
    return hwnds


def find_acad_main_hwnd():
    """Identify the true AutoCAD main application frame hwnd.

    The acad.exe process owns 20+ top-level helper windows, tooltips, and splash screens.
    The single definitive discriminator is the MFC MDI frame window class 'AfxMDIFrame'.
    """
    user32 = ctypes.windll.user32
    candidates = []
    for hwnd in find_acad_hwnds():
        if not user32.IsWindowVisible(hwnd):
            continue
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        if cls.value.startswith("AfxMDIFrame"):
            return hwnd
        candidates.append(hwnd)

    best, best_area = None, 0
    for hwnd in candidates:
        r = wintypes.RECT()
        if user32.GetWindowRect(hwnd, ctypes.byref(r)):
            area = (r.right - r.left) * (r.bottom - r.top)
            if area > best_area:
                best, best_area = hwnd, area
    return best


def autocad_window():
    """Returns uiautomation Control for the verified main application frame."""
    hwnd = find_acad_main_hwnd()
    if not hwnd:
        return None
    return auto.ControlFromHandle(hwnd)


def ensure_autocad_foreground() -> None:
    """Activates and maximizes the main frame to guarantee layout availability."""
    user32 = ctypes.windll.user32
    hwnd = find_acad_main_hwnd()
    if hwnd:
        user32.ShowWindow(hwnd, 3)  # SW_SHOWMAXIMIZED
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.4)


def resolve_acad_exe() -> str:
    """Discovers acad.exe executable path via env or standard Program Files locations."""
    import os
    env = os.environ.get("AUTOCAD_EXE")
    if env and Path(env).is_file():
        return env

    candidates = sorted(Path("C:/Program Files/Autodesk").glob("AutoCAD*/acad.exe"))
    if candidates:
        return str(candidates[-1])
    raise RuntimeError(
        "No acad.exe found. Set AUTOCAD_EXE environment variable or install AutoCAD."
    )


def wait_autocad_ready(timeout_s: int = 300) -> None:
    """Waits until the main AfxMDIFrame window is rendered and active."""
    deadline = time.time() + timeout_s
    last_note = 0.0
    while time.time() < deadline:
        hwnd = find_acad_main_hwnd()
        if hwnd:
            main = auto.ControlFromHandle(hwnd)
            if main.Exists(0.5, 0):
                ensure_autocad_foreground()
                return
        now = time.time()
        if now - last_note > 15:
            print("[wait_ready] waiting for AutoCAD main frame ...")
            last_note = now
        time.sleep(2)
    raise RuntimeError(f"AutoCAD main frame not found within {timeout_s}s")


def attach_or_launch(timeout_s: int = 300) -> str:
    """Attaches to running instance or launches new AutoCAD process."""
    if find_acad_main_hwnd():
        wait_autocad_ready(60)
        return "attached"
    exe = resolve_acad_exe()
    print(f"[launch] starting {ascii_safe(exe)}")
    subprocess.Popen([exe])
    wait_autocad_ready(timeout_s)
    time.sleep(5)
    return "launched"


# =========================================================================
# Command Line & Input Primitives
# =========================================================================

def _command_line_exists() -> bool:
    main = autocad_window()
    if main is None:
        return False
    return main.EditControl(searchDepth=8, AutomationId="local:AutoCompleteEdit_1").Exists(0.5, 0)


def click_command_line(timeout_s: float = 10.0) -> bool:
    """Directly sets UIA focus to command line edit control."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        main = autocad_window()
        if main is not None:
            cmd_edit = main.EditControl(searchDepth=8, AutomationId="local:AutoCompleteEdit_1")
            if cmd_edit.Exists(1.0, 0):
                cmd_edit.SetFocus()
                time.sleep(0.2)
                return True
        time.sleep(1.0)
    return False


def cmd_seq(parts: list[str]) -> None:
    """Injects a sequence of commands with Enter termination."""
    ensure_autocad_foreground()
    if not click_command_line():
        raise RuntimeError("AutoCAD command line not found - is AutoCAD running?")
    for part in parts:
        auto.SendKeys(part, waitTime=0.03)
        auto.SendKeys("{Enter}", waitTime=0.05)


def run_command(text: str) -> None:
    cmd_seq([text])


def _drawing_open() -> bool:
    """Verifies that an active drawing canvas pane exists and Start tab is exited."""
    main = autocad_window()
    if main is None:
        return False
    title = main.Name or ""
    if "[Start]" in title:
        return False
    for aid in ("59648", "59649", "59650"):
        pane = main.PaneControl(AutomationId=aid, searchDepth=8)
        if pane.Exists(0.3, 0):
            r = pane.BoundingRectangle
            if r.width() > 100 and r.height() > 100:
                return True
    return False


def _visible_click(ctrl) -> bool:
    """Dispatches physical cursor movement (WM_MOUSEMOVE) + Click to control."""
    def _center(c):
        try:
            r = c.BoundingRectangle
            if r is not None and r.width() > 0 and r.height() > 0:
                return (r.left + r.right) // 2, (r.top + r.bottom) // 2
        except Exception:
            pass
        return None

    pt = _center(ctrl)
    if pt is None:
        try:
            for child in ctrl.GetChildren():
                pt = _center(child)
                if pt is not None:
                    break
        except Exception:
            pass
    if pt is not None:
        try:
            auto.MoveTo(pt[0], pt[1])
            time.sleep(0.1)
            auto.Click(pt[0], pt[1])
            return True
        except Exception:
            pass
    try:
        ctrl.GetInvokePattern().Invoke()
        return True
    except Exception:
        return False


def _click_qat_new(main) -> bool:
    """Locates and clicks the Quick Access Toolbar 'New' control."""
    try:
        qat = main.CustomControl(searchDepth=12, AutomationId="AcQATNew_RibbonItemControl")
        if qat.Exists(1.5, 0):
            if _visible_click(qat):
                return True
    except Exception:
        pass
    try:
        btn = main.ButtonControl(searchDepth=12, Name="New")
        if btn.Exists(1.0, 0):
            btn.Click()
            return True
    except Exception:
        pass
    return False


def new_drawing(max_attempts: int = 4) -> None:
    """Opens a fresh drawing, reliably transitioning out of zero-doc Start tab."""
    if _drawing_open():
        print("[new_drawing] a drawing is already open - skipping")
        return

    main = autocad_window()
    if main is None:
        raise RuntimeError("AutoCAD main window not found")

    for attempt in range(1, max_attempts + 1):
        print(f"[new_drawing] attempt {attempt}")
        ensure_autocad_foreground()
        time.sleep(0.5)

        for _ in range(2):
            auto.SendKeys("{Escape}")
            time.sleep(0.3)

        st = auto.WindowControl(searchDepth=4, SubName="Select template")
        if st.Exists(0.5, 0):
            st.SendKeys("{Escape}")
            time.sleep(0.5)

        if _drawing_open():
            return

        if not _click_qat_new(main):
            print("[new_drawing] QAT New control missed, sending Ctrl+N...")
            auto.SendKeys("^n")
        time.sleep(2.0)

        dialog = auto.WindowControl(searchDepth=4, SubName="Select template")
        if dialog.Exists(3.0, 0):
            file_list = dialog.ListControl(searchDepth=5)
            acad_item = (file_list.ListItemControl(searchDepth=3, Name="acad")
                         if file_list.Exists(1, 0) else None)
            if acad_item is not None and acad_item.Exists(1, 0):
                acad_item.DoubleClick()
            else:
                dialog.SendKeys("{Enter}")
            time.sleep(3.0)
        else:
            auto.SendKeys("{Enter}")
            time.sleep(2.0)

        auto.SendKeys("{Escape}", waitTime=0.05)
        time.sleep(0.5)

        if _drawing_open():
            print("[new_drawing] drawing open")
            return

    raise RuntimeError(f"Failed to create a drawing after {max_attempts} attempts")


# =========================================================================
# Physical Cursor & Drag Operations
# =========================================================================

def explicit_click(x: int, y: int) -> None:
    """Coordinates-targeted cursor move and physical click."""
    auto.SetCursorPos(x, y)
    time.sleep(0.25)
    auto.Click(x, y)
    time.sleep(0.4)


def click_ctrl(ctrl) -> None:
    """Invokes DoDefaultAction with physical click fallback."""
    invoked = False
    try:
        pat = ctrl.GetLegacyIAccessiblePattern()
        if pat is not None:
            pat.DoDefaultAction()
            invoked = True
    except Exception:
        pass
    if not invoked:
        r = ctrl.BoundingRectangle
        explicit_click((r.left + r.right) // 2, (r.top + r.bottom) // 2)


def get_onscreen_rect(node, attempts: int = 5, delay_s: float = 0.3):
    """Scrolls virtualization nodes into view and retrieves valid non-zero bounds."""
    rect = None
    for _ in range(attempts):
        try:
            scroll = node.GetScrollItemPattern()
            if scroll:
                scroll.ScrollIntoView()
        except Exception:
            pass
        try:
            rect = node.BoundingRectangle
        except Exception:
            rect = None
        if rect and rect.width() > 0 and rect.height() > 0:
            return rect
        time.sleep(delay_s)
    raise RuntimeError(
        f"'{getattr(node, 'Name', '?')}' has zero-size bounds after {attempts} scroll attempts"
    )


def win32_mouse_drag(x1: int, y1: int, x2: int, y2: int,
                     steps: int = 30, step_delay_s: float = 0.05,
                     down_dwell_s: float = 0.2, up_dwell_s: float = 0.2) -> None:
    """Interpolated Win32 mouse drag (~1.5s total time) for tree reordering."""
    user32 = ctypes.windll.user32
    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004
    user32.SetCursorPos(int(x1), int(y1))
    time.sleep(0.1)
    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(down_dwell_s)
    for i in range(1, steps + 1):
        nx = int(x1 + (x2 - x1) * i / steps)
        ny = int(y1 + (y2 - y1) * i / steps)
        user32.SetCursorPos(nx, ny)
        time.sleep(step_delay_s)
    time.sleep(up_dwell_s)
    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
    time.sleep(0.1)


# =========================================================================
# Dialog & Modal Management
# =========================================================================

def wait_for_dialog(title: str, timeout: float = 30) -> None:
    """Multi-container dialog search (desktop root, MDI frame, internal panes)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if auto.WindowControl(searchDepth=10, SubName=title).Exists(0.5, 0):
                return
        except Exception:
            pass
        acad = autocad_window()
        if acad is not None and acad.Exists(1, 0):
            try:
                if acad.WindowControl(searchDepth=10, SubName=title).Exists(0.5, 0):
                    return
                if acad.PaneControl(searchDepth=15, SubName=title).Exists(0.5, 0):
                    return
            except Exception:
                pass
        time.sleep(0.5)
    raise RuntimeError(f"Timeout waiting for dialog '{title}'")


def find_dialog(title: str):
    for ctor in (lambda: auto.WindowControl(searchDepth=10, SubName=title),
                 lambda: autocad_window().WindowControl(searchDepth=10, SubName=title),
                 lambda: autocad_window().PaneControl(searchDepth=15, SubName=title)):
        try:
            c = ctor()
            if c is not None and c.Exists(0.5, 0):
                return c
        except Exception:
            continue
    return None


def click_dialog_named(dlg, name: str) -> None:
    ctrl = dlg.Control(searchDepth=12, Name=name)
    if not ctrl.Exists(2.0, 0):
        raise RuntimeError(f"'{name}' not found in dialog")
    click_ctrl(ctrl)
    time.sleep(0.2)


def click_dialog_aid(dlg, aid: str) -> None:
    ctrl = dlg.Control(searchDepth=12, AutomationId=aid)
    if not ctrl.Exists(2.0, 0):
        raise RuntimeError(f"control aid={aid} not found in dialog")
    r = ctrl.BoundingRectangle
    explicit_click((r.left + r.right) // 2, (r.top + r.bottom) // 2)


def click_radio_by_name(dlg, name: str) -> None:
    radio = dlg.RadioButtonControl(searchDepth=10, Name=name)
    if not radio.Exists(2.0, 0):
        raise RuntimeError(f"Radio '{name}' not found")
    r = radio.BoundingRectangle
    explicit_click((r.left + r.right) // 2, (r.top + r.bottom) // 2)
    time.sleep(0.3)


_OPEN_SIDE_EFFECT_DIALOGS = (
    "Sheet Set Manager - DST File Not Found",
    "References - Not Found Files",
)
_OPEN_SIDE_EFFECT_BUTTONS = (
    "Ignore the lost DST associativity",
    "Ignore unresolved reference files",
    "Ignore",
    "Close",
)


def dismiss_open_side_effect_dialogs(max_rounds: int = 3) -> list:
    """Non-blocking dismissal of known benign side-effect prompts."""
    dismissed = []
    for _ in range(max_rounds):
        acted = False
        for win in auto.GetRootControl().GetChildren():
            try:
                if win.ControlTypeName != "WindowControl":
                    continue
                if win.Name not in _OPEN_SIDE_EFFECT_DIALOGS:
                    continue
            except Exception:
                continue
            for button_name in _OPEN_SIDE_EFFECT_BUTTONS:
                try:
                    btn = win.ButtonControl(searchDepth=12, Name=button_name)
                    if not btn.Exists(0.3, 0):
                        continue
                    rect = btn.BoundingRectangle
                    if (rect.right - rect.left) <= 0 or (rect.bottom - rect.top) <= 0:
                        continue
                    btn.Click()
                    time.sleep(0.5)
                    dismissed.append(win.Name)
                    acted = True
                    break
                except Exception:
                    continue
            if acted:
                break
        if not acted:
            break
    return dismissed


def dismiss_sheet_set_manager_error(max_wait_s: float = 8.0) -> bool:
    """Dismisses transient reopen alerts if encountered."""
    deadline = time.time() + max_wait_s
    dismissed = False
    while time.time() < deadline:
        err = auto.WindowControl(searchDepth=5, SubName="Sheet Set Manager Error")
        if err.Exists(0.3, 0):
            for name in ("OK", "Close"):
                btn = err.ButtonControl(Name=name)
                if btn.Exists(0.5, 0):
                    try:
                        btn.Click()
                    except Exception:
                        r = btn.BoundingRectangle
                        explicit_click((r.left + r.right) // 2, (r.top + r.bottom) // 2)
                    time.sleep(0.5)
                    dismissed = True
                    break
            if dismissed:
                continue
        if not err.Exists(0.2, 0):
            break
        time.sleep(0.3)
    return dismissed


def dismiss_any_stray_dialogs() -> None:
    """Cleanup mechanism to dismiss pending modal prompts via Cancel."""
    for title in ("New Sheet", "Select Layout as Sheet Template",
                  "Rename & Renumber Sheet", "Create Sheet Set"):
        dlg = auto.WindowControl(searchDepth=4, SubName=title)
        if not dlg.Exists(1.0, 0):
            continue
        cancel = dlg.ButtonControl(searchDepth=6, Name="Cancel")
        if not cancel.Exists(1.0, 0):
            continue
        r = get_onscreen_rect(cancel)
        explicit_click((r.left + r.right) // 2, (r.top + r.bottom) // 2)
        time.sleep(0.8)

        confirm = auto.WindowControl(searchDepth=4, SubName="Cancel")
        if confirm.Exists(1.0, 0):
            yes = confirm.ButtonControl(searchDepth=6, Name="Yes")
            if yes.Exists(1.0, 0):
                yr = get_onscreen_rect(yes)
                explicit_click((yr.left + yr.right) // 2, (yr.top + yr.bottom) // 2)
                time.sleep(0.8)


# =========================================================================
# Computer Vision / Pixel Scanning (SSM Tab Strip)
# =========================================================================

def _find_ssm_tab_strip(ssm):
    """Detects vertical rotated text tabs by pixel scanning the palette boundary.
    SSM vertical tabs are owner-drawn without UIA representations.
    """
    from PIL import ImageGrab

    r = ssm.BoundingRectangle
    img = ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom))
    px = img.load()
    w, h = img.size

    def bands(x0, x1, y_limit, thresh=300, min_h=8, max_h=90, merge_gap=20):
        rows = []
        for y in range(y_limit):
            hit = False
            for x in range(x0, x1):
                rr, gg, bb = px[x, y][:3]
                if rr + gg + bb > thresh:
                    hit = True
                    break
            rows.append(hit)
        raw = []
        start = None
        for y in range(y_limit + 1):
            on = rows[y] if y < y_limit else False
            if on and start is None:
                start = y
            elif not on and start is not None:
                raw.append((start, y))
                start = None
        merged = []
        for s, e in raw:
            if merged and s - merged[-1][1] < merge_gap:
                merged[-1] = (merged[-1][0], e)
            else:
                merged.append((s, e))
        return [(s, e) for s, e in merged if min_h <= e - s <= max_h]

    y_limit = h // 2
    left = bands(4, 26, y_limit)
    right = bands(w - 26, w - 4, y_limit)

    for cand, is_left in ((left, True), (right, False)):
        if len(cand) == 3:
            centers = [(s + e) // 2 for s, e in cand]
            click_x = r.left + 14 if is_left else r.right - 14
            return click_x, centers
    return None


def _click_ssm_tab(ssm, index: int, pane_subname: str) -> None:
    found = _find_ssm_tab_strip(ssm)
    if found is None:
        raise RuntimeError(
            "SSM tab strip not found by pixel scan (expected 3 text bands on palette edge)"
        )
    click_x, centers = found
    r = ssm.BoundingRectangle
    auto.Click(click_x, r.top + centers[index])
    time.sleep(0.6)
    pane = auto.PaneControl(searchDepth=10, SubName=pane_subname)
    if not pane.Exists(3.0, 0):
        raise RuntimeError(f"{pane_subname} pane not visible after clicking SSM tab #{index}")


def _ssm_palette():
    ssm = auto.PaneControl(searchDepth=10, SubName="Sheet Set Manager")
    if not ssm.Exists(3.0, 0):
        raise RuntimeError("Sheet Set Manager palette not found — run command SSM first")
    return ssm


def switch_to_sheet_list() -> None:
    if auto.PaneControl(searchDepth=10, SubName="Sheet List").Exists(0.5, 0):
        return
    _click_ssm_tab(_ssm_palette(), 0, "Sheet List")


def switch_to_sheet_views() -> None:
    if auto.PaneControl(searchDepth=10, SubName="Sheet Views").Exists(0.5, 0):
        return
    _click_ssm_tab(_ssm_palette(), 1, "Sheet Views")


def sheet_list_tree():
    switch_to_sheet_list()
    pane = auto.PaneControl(searchDepth=10, SubName="Sheet List")
    tree = pane.TreeControl(searchDepth=5)
    if not tree.Exists(2.0, 0):
        raise RuntimeError("Tree control not found inside Sheet List pane")
    return tree


def sheet_views_tree():
    switch_to_sheet_views()
    sv = auto.PaneControl(searchDepth=10, SubName="Sheet Views")
    tree = sv.TreeControl(searchDepth=8)
    if not tree.Exists(3.0, 0):
        raise RuntimeError("Tree control not found in Sheet Views pane")
    return tree


def click_view_by_category() -> None:
    """Activates 'View by Category' header in Sheet Views pane."""
    sv = auto.PaneControl(searchDepth=10, SubName="Sheet Views")
    if not sv.Exists(2.0, 0):
        raise RuntimeError("Sheet Views pane not visible")
    parent = sv.PaneControl(searchDepth=8, AutomationId="30001")
    if not parent.Exists(2.0, 0):
        raise RuntimeError("Sheet Views content pane (aid=30001) not found")
    pr = parent.BoundingRectangle
    cx, cy = pr.left + 240, pr.top + 11
    user32 = ctypes.windll.user32
    user32.SetCursorPos(int(cx), int(cy))
    time.sleep(0.1)
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.05)
    user32.mouse_event(0x0004, 0, 0, 0, 0)
    time.sleep(0.4)


def expand_all_tree(tree, max_depth: int = 8) -> int:
    """Recursively expands all collapsed nodes using ExpandCollapsePattern."""
    count = 0

    def expand_recursive(node, depth):
        nonlocal count
        if depth > max_depth:
            return
        for c in node.GetChildren():
            if c.ControlTypeName != "TreeItemControl":
                continue
            try:
                ec = c.GetExpandCollapsePattern()
                if ec is not None and ec.ExpandCollapseState == 0:
                    ec.Expand()
                    count += 1
                    time.sleep(0.2)
            except Exception:
                pass
            expand_recursive(c, depth + 1)

    expand_recursive(tree, 0)
    return count


# =========================================================================
# Tree Node Disambiguation & Traversal
# =========================================================================

def is_treeitem(node) -> bool:
    return getattr(node, "ControlTypeName", "") == "TreeItemControl"


def _is_real_leaf_via_context_menu(node, leaf_marker: str) -> bool:
    """Differentiates leaf items from empty subsets using right-click context menu inspection."""
    try:
        r = node.BoundingRectangle
        if r.width() == 0 or r.height() == 0:
            return False
        cx, cy = (r.left + r.right) // 2, (r.top + r.bottom) // 2
        auto.Click(cx, cy)
        time.sleep(0.2)
        auto.RightClick(cx, cy)
        time.sleep(0.3)
        menu = auto.MenuControl(searchDepth=5)
        is_leaf = False
        if menu.Exists(1.5, 0):
            def has_marker(n):
                for c in n.GetChildren():
                    if c.ControlTypeName == "MenuItemControl" and (c.Name or "") == leaf_marker:
                        return True
                    if has_marker(c):
                        return True
                return False
            is_leaf = has_marker(menu)
        auto.SendKeys("{Escape}")
        time.sleep(0.2)
        return is_leaf
    except Exception:
        return False


def is_real_sheet(node) -> bool:
    return _is_real_leaf_via_context_menu(node, "Open")


def is_expandable_subset(node) -> bool:
    try:
        pat = node.GetExpandCollapsePattern()
        if pat is None:
            return False
        if pat.ExpandCollapseState != 3:
            return True
        return not is_real_sheet(node)
    except Exception:
        return False


def is_view_leaf(node) -> bool:
    try:
        ec = node.GetExpandCollapsePattern()
        if ec is None:
            return False
        if ec.ExpandCollapseState != 3:
            return False
        return _is_real_leaf_via_context_menu(node, "Display")
    except Exception:
        return False


def collect_leaf_sheets_with_parent(tree, max_depth: int = 6) -> list:
    sheets: list = []

    def walk(node, parent_name, depth):
        if depth > max_depth:
            return
        for child in node.GetChildren():
            if not is_treeitem(child):
                continue
            if is_expandable_subset(child):
                walk(child, (child.Name or "").strip(), depth + 1)
            else:
                sheets.append((child, parent_name))

    walk(tree, "", 0)
    return sheets


def walk_sheet_views_tree(tree):
    def walk(node, parent_name, depth):
        for c in node.GetChildren():
            if c.ControlTypeName != "TreeItemControl":
                continue
            name = (c.Name or "").strip()
            yield c, parent_name, depth
            yield from walk(c, name, depth + 1)
    yield from walk(tree, "", 0)


def find_root_by_name(tree, name: str):
    roots = [c for c in tree.GetChildren() if is_treeitem(c)]
    return next(
        (n for n in roots if name.lower() in (n.Name or "").lower()),
        None,
    )


def discover_subset_names(tree, set_name: str) -> list:
    root = find_root_by_name(tree, set_name)
    if root is None:
        raise RuntimeError(f"Sheet set root containing '{set_name}' not found")
    return [
        (c.Name or "").strip()
        for c in root.GetChildren()
        if is_treeitem(c) and is_expandable_subset(c)
    ]


def read_active_sheet_set_name(set_name: str | None = None) -> str:
    tree = sheet_list_tree()
    if set_name:
        root = find_root_by_name(tree, set_name)
        return (root.Name or "").strip() if root else ""
    roots = [c for c in tree.GetChildren() if is_treeitem(c)]
    return (roots[0].Name or "").strip() if roots else ""


# =========================================================================
# Context Menu Operations
# =========================================================================

def right_click_root(state: State) -> None:
    name = state.last_sheet_set_name
    if not name:
        raise RuntimeError("No sheet set name known yet")
    tree = sheet_list_tree()
    root = find_root_by_name(tree, name)
    if root is None:
        roots = [c for c in tree.GetChildren() if is_treeitem(c)]
        raise RuntimeError(
            f"Sheet set root containing '{name}' not found — roots: "
            f"{[ascii_safe(n.Name) for n in roots]}"
        )
    r = get_onscreen_rect(root)
    cx, cy = (r.left + r.right) // 2, (r.top + r.bottom) // 2
    explicit_click(cx, cy)
    auto.SetCursorPos(cx, cy)
    time.sleep(0.25)
    auto.RightClick(cx, cy)
    time.sleep(0.5)


def right_click_sheet_by_title(state: State, title: str) -> None:
    tree = sheet_list_tree()
    match, sheets = _find_leaf_sheet_by_title(tree, title)
    if match is None:
        raise RuntimeError(
            f"Sheet treeitem containing '{title}' not found — found: "
            f"{[ascii_safe(s.Name) for s, _ in sheets]}"
        )
    r = get_onscreen_rect(match)
    cx, cy = (r.left + r.right) // 2, (r.top + r.bottom) // 2
    explicit_click(cx, cy)
    auto.SetCursorPos(cx, cy)
    time.sleep(0.25)
    auto.RightClick(cx, cy)
    time.sleep(0.5)


def _find_leaf_sheet_by_title(tree, title: str, attempts: int = 4, delay_s: float = 1.5):
    sheets = []
    for attempt in range(attempts):
        sheets = collect_leaf_sheets_with_parent(tree)
        match = next(
            ((node, parent) for node, parent in sheets
             if title.lower() in (node.Name or "").lower()),
            None,
        )
        if match is not None:
            return match[0], sheets
        if attempt < attempts - 1:
            time.sleep(delay_s)
    return None, sheets


def click_open_context_menu_item(name: str) -> None:
    menu = auto.MenuControl(searchDepth=6)
    if not menu.Exists(3.0, 0):
        raise RuntimeError("No context menu is currently open")

    def find_item(ctrl):
        for c in ctrl.GetChildren():
            if c.ControlTypeName == "MenuItemControl" and (c.Name or "") == name:
                return c
            found = find_item(c)
            if found is not None:
                return found
        return None

    item = find_item(menu)
    if item is None:
        def collect_names(ctrl):
            names = []
            for c in ctrl.GetChildren():
                if c.ControlTypeName == "MenuItemControl":
                    names.append(c.Name)
                names.extend(collect_names(c))
            return names
        raise RuntimeError(
            f"Menu item '{name}' not found — found items: {collect_names(menu)}"
        )
    r = item.BoundingRectangle
    explicit_click((r.left + r.right) // 2, (r.top + r.bottom) // 2)


# =========================================================================
# Create Sheet Set Wizard
# =========================================================================

def open_wizard_to_example_page(scratch_folder: Path) -> None:
    dismiss_any_stray_dialogs()
    ensure_autocad_foreground()
    click_command_line()
    auto.SendKeys("NEWSHEETSET", waitTime=0.03)
    auto.SendKeys("{Enter}", waitTime=0.05)
    wait_for_dialog("Create Sheet Set - Begin")
    begin = find_dialog("Create Sheet Set - Begin")
    click_radio_by_name(begin, "An example sheet set")
    click_dialog_aid(begin, "290")
    wait_for_dialog("Browse for Sheet Set Folder")
    browse = find_dialog("Browse for Sheet Set Folder")
    click_dialog_aid(browse, "1001")
    auto.SendKeys("{Ctrl}a", waitTime=0.05)
    auto.SendKeys(str(scratch_folder), waitTime=0.03)
    time.sleep(0.3)
    auto.SendKeys("{Enter}", waitTime=0.05)
    time.sleep(0.6)

    if auto.WindowControl(searchDepth=4, SubName="Browse for Sheet Set Folder").Exists(1, 0):
        auto.SendKeys("{Enter}", waitTime=0.05)
        time.sleep(0.6)
    click_dialog_named(begin, "Next >")
    time.sleep(0.5)
    wait_for_dialog("Create Sheet Set - Sheet Set Example")


def discover_templates() -> list[str]:
    dlg = auto.WindowControl(searchDepth=10, SubName="Create Sheet Set")
    if not dlg.Exists(3.0, 0):
        raise RuntimeError("Create Sheet Set wizard not found for template discovery")
    tmpl_tree = dlg.Control(searchDepth=6, AutomationId="315")
    if not tmpl_tree.Exists(3.0, 0):
        raise RuntimeError("Sheet Set Example template list (aid 315) not found")
    names = [
        (c.Name or "").strip() for c in tmpl_tree.GetChildren()
        if (c.Name or "").strip()
    ]
    if not names:
        raise RuntimeError("No example templates discovered in the wizard")
    return names


def click_template_by_name(template_name: str) -> None:
    dlg = auto.WindowControl(searchDepth=10, SubName="Create Sheet Set - Sheet Set Example")
    if not dlg.Exists(3.0, 0):
        raise RuntimeError(f"Example page not open when selecting '{template_name}'")
    tree = dlg.Control(searchDepth=6, AutomationId="315")
    if not tree.Exists(3.0, 0):
        raise RuntimeError("Sheet Set Example template list (aid 315) not found")
    target = next(
        (c for c in tree.GetChildren() if (c.Name or "").strip() == template_name),
        None,
    )
    if target is None:
        raise RuntimeError(f"Template '{template_name}' not found in the example list")
    r = get_onscreen_rect(target)
    cx, cy = (r.left + r.right) // 2, (r.top + r.bottom) // 2
    explicit_click(cx, cy)
    time.sleep(0.3)
    if not target.GetSelectionItemPattern().IsSelected:
        explicit_click(cx, cy)
        time.sleep(0.3)
    if not target.GetSelectionItemPattern().IsSelected:
        raise RuntimeError(f"Clicked '{template_name}' but it never became selected")


def finish_wizard_for_template(state: State, template_name: str) -> None:
    click_template_by_name(template_name)
    example_page = auto.WindowControl(searchDepth=10, SubName="Create Sheet Set - Sheet Set Example")
    click_dialog_named(example_page, "Next >")
    time.sleep(0.5)
    wait_for_dialog("Create Sheet Set - Sheet Set Details")
    details = find_dialog("Create Sheet Set - Sheet Set Details")

    click_dialog_aid(details, "288")
    time.sleep(0.5)
    name = _rand_name(state, "set")
    auto.SendKeys(name, waitTime=0.05)
    state.last_sheet_set_name = name
    print(f"[wizard] sheet set name: {name}")
    time.sleep(0.5)

    click_dialog_aid(details, "289")
    time.sleep(0.5)
    auto.SendKeys("add some test description", waitTime=0.05)
    time.sleep(0.5)

    click_dialog_named(details, "Next >")
    time.sleep(0.5)
    wait_for_dialog("Create Sheet Set - Confirm")
    confirm = find_dialog("Create Sheet Set - Confirm")
    click_dialog_named(confirm, "Finish")
    time.sleep(3)


# =========================================================================
# Sheet Operations & Reordering
# =========================================================================

def create_new_sheet(state: State, open_in_editor: bool) -> str:
    dlg = auto.WindowControl(searchDepth=4, SubName="New Sheet")
    if not dlg.Exists(3.0, 0):
        raise RuntimeError("'New Sheet' dialog not found")

    number = str(random.randint(10, 999))
    title = _rand_name(state, "sheet")

    num_field = dlg.EditControl(searchDepth=4, AutomationId="1106")
    if not num_field.Exists(2.0, 0):
        raise RuntimeError("Number field (1106) not found in New Sheet dialog")
    r = num_field.BoundingRectangle
    explicit_click((r.left + r.right) // 2, (r.top + r.bottom) // 2)
    auto.SendKeys("{Ctrl}a", waitTime=0.05)
    auto.SendKeys(number, waitTime=0.05)
    time.sleep(0.2)

    title_field = dlg.EditControl(searchDepth=4, AutomationId="1108")
    if not title_field.Exists(2.0, 0):
        raise RuntimeError("Sheet title field (1108) not found in New Sheet dialog")
    r = title_field.BoundingRectangle
    explicit_click((r.left + r.right) // 2, (r.top + r.bottom) // 2)
    auto.SendKeys("{Ctrl}a", waitTime=0.05)
    auto.SendKeys(title, waitTime=0.05)
    time.sleep(0.2)

    actual_number = num_field.GetValuePattern().Value
    actual_title = title_field.GetValuePattern().Value
    if actual_number != number or actual_title != title:
        raise RuntimeError(
            f"Field values didn't stick before OK - number: wanted "
            f"{number!r} got {actual_number!r}; title: wanted {title!r} got {actual_title!r}"
        )

    if not open_in_editor:
        checkbox = dlg.CheckBoxControl(searchDepth=4, AutomationId="1115")
        if not checkbox.Exists(2.0, 0):
            raise RuntimeError("'Open in drawing editor' checkbox (1115) not found")
        pat = checkbox.GetTogglePattern()
        if pat is None or pat.ToggleState != 0:
            r = checkbox.BoundingRectangle
            explicit_click((r.left + r.right) // 2, (r.top + r.bottom) // 2)
            pat = checkbox.GetTogglePattern()
        if pat is not None and pat.ToggleState != 0:
            raise RuntimeError("Could not uncheck 'Open in drawing editor'")

    ok_btn = dlg.ButtonControl(searchDepth=4, AutomationId="1")
    if not ok_btn.Exists(2.0, 0):
        raise RuntimeError("OK button (aid 1) not found in New Sheet dialog")
    r = ok_btn.BoundingRectangle
    ok_xy = ((r.left + r.right) // 2, (r.top + r.bottom) // 2)
    explicit_click(*ok_xy)
    time.sleep(1.5)
    if dlg.Exists(1.0, 0):
        explicit_click(*ok_xy)
        time.sleep(1.5)
    if dlg.Exists(1.0, 0):
        raise RuntimeError("'New Sheet' dialog still open after OK twice")

    state.last_sheet_title = title
    state.new_sheet_titles.append(title)
    return title


def handle_blank_template_sheet_picker() -> None:
    dwt = _blank_template_sheet_dwt()
    if not dwt:
        print("[sheet_set] no SheetSets .dwt resolved for this install; skipping")
        return

    dlg = auto.WindowControl(searchDepth=4, Name="Select Layout as Sheet Template")
    if not dlg.Exists(2.0, 0):
        return

    btn = dlg.Control(searchDepth=6, AutomationId="1166")
    r = get_onscreen_rect(btn)
    explicit_click((r.left + r.right) // 2, (r.top + r.bottom) // 2)
    time.sleep(1.5)

    browse = next(
        (c for c in dlg.GetChildren() if c.ControlTypeName == "WindowControl"),
        None,
    )
    if browse is None:
        raise RuntimeError("Nested 'Select Drawing' file browser did not open")
    fname = browse.Control(searchDepth=6, AutomationId="13006")
    fr = get_onscreen_rect(fname)
    explicit_click((fr.left + fr.right) // 2, (fr.top + fr.bottom) // 2)
    time.sleep(0.3)
    auto.SendKeys("{Ctrl}a", waitTime=0.05)
    auto.SendKeys(dwt, waitTime=0.01)
    time.sleep(0.3)
    auto.SendKeys("{Enter}", waitTime=0.1)
    time.sleep(1.5)

    lst = dlg.Control(searchDepth=6, AutomationId="1168")
    items = lst.GetChildren()
    if not items:
        raise RuntimeError(f"No layouts found in template '{dwt}'")
    ir = get_onscreen_rect(items[0])
    explicit_click((ir.left + ir.right) // 2, (ir.top + ir.bottom) // 2)
    time.sleep(0.3)

    ok = dlg.Control(searchDepth=6, AutomationId="1")
    orct = get_onscreen_rect(ok)
    explicit_click((orct.left + orct.right) // 2, (orct.top + orct.bottom) // 2)
    time.sleep(1.5)


def _blank_template_sheet_dwt() -> str:
    """Dynamically resolves built-in SheetSets template across language profiles."""
    import os
    env = os.environ.get("SHEETSET_JOURNEY_TEMPLATE_DWT")
    if env and Path(env).is_file():
        return env
    exe = resolve_acad_exe()
    root = Path(exe).parent

    candidates = []
    candidates.extend(root.glob("UserDataCache/*/Template/SheetSets/*.dwt"))
    candidates.extend(root.glob("UserDataCache/Template/SheetSets/*.dwt"))
    candidates.extend(root.glob("Template/SheetSets/*.dwt"))

    appdata = os.environ.get("LOCALAPPDATA")
    if appdata:
        candidates.extend(Path(appdata).glob("Autodesk/AutoCAD*/R*/*/Template/SheetSets/*.dwt"))

    dwts = [p for p in candidates if p.is_file()]
    preferred = [d for d in dwts if "architectural" in d.stem.lower()]
    if preferred:
        return str(preferred[0])
    if dwts:
        return str(dwts[0])
    return ""


def drag_sheet_into_subset(state: State, title: str, subset_name: str) -> None:
    """Nesting drag operation: drops sheet on subset center row."""
    tree = sheet_list_tree()
    src, sheets = _find_leaf_sheet_by_title(tree, title)
    if src is None:
        raise RuntimeError(
            f"Sheet '{title}' not found to drag — found: "
            f"{[ascii_safe(n.Name) for n, _ in sheets]}"
        )
    root = find_root_by_name(tree, state.last_sheet_set_name)
    if root is None:
        raise RuntimeError("Sheet set root not found")
    subsets = [c for c in root.GetChildren() if is_treeitem(c)]
    target = next(
        (s for s in subsets if (s.Name or "").strip().lower() == subset_name.lower()),
        None,
    )
    if target is None:
        raise RuntimeError(
            f"Subset '{subset_name}' not found — found: "
            f"{[ascii_safe(s.Name) for s in subsets]}"
        )

    sr = get_onscreen_rect(src)
    src_x, src_y = (sr.left + sr.right) // 2, (sr.top + sr.bottom) // 2
    explicit_click(src_x, src_y)

    tr = get_onscreen_rect(target)
    dst_x = (tr.left + tr.right) // 2
    dst_y = (tr.top + tr.bottom) // 2

    print(f"[drag_into_subset] '{title}' -> '{subset_name}'")
    win32_mouse_drag(src_x, src_y, dst_x, dst_y)
    state.new_sheet_target_subsets[title] = subset_name


def _sheet_children_by_parent(tree) -> dict:
    result: dict = {}

    def walk(node, parent_name, depth):
        if depth > 6:
            return
        for child in node.GetChildren():
            if not is_treeitem(child):
                continue
            if is_expandable_subset(child):
                walk(child, (child.Name or "").strip(), depth + 1)
            else:
                result.setdefault(parent_name, []).append(
                    (child, (child.Name or "").strip())
                )

    walk(tree, "<root>", 0)
    return result


def reorder_sheets_sibling(state: State, min_moves: int = 2) -> dict:
    """Same-level reorder: drags sheet to top edge of target sibling item."""
    tree = sheet_list_tree()
    expand_all_tree(tree)
    by_parent = _sheet_children_by_parent(tree)

    candidates = [
        (p, kids) for p, kids in by_parent.items()
        if len(kids) >= 2 and p != "<root>"
    ]
    if not candidates:
        candidates = [(p, kids) for p, kids in by_parent.items() if len(kids) >= 2]
    if not candidates:
        raise RuntimeError(
            "No level with >=2 sheets to sibling-reorder — "
            f"structure: {[(p, [n for _, n in k]) for p, k in by_parent.items()]}"
        )
    parent_name, _ = max(candidates, key=lambda kv: len(kv[1]))
    print(f"[sibling_reorder] reordering within '{ascii_safe(parent_name)}'")

    tree_rect = tree.BoundingRectangle

    def clamp(x, y, margin=4):
        return (
            min(max(x, tree_rect.left + margin), tree_rect.right - margin),
            min(max(y, tree_rect.top + margin), tree_rect.bottom - margin),
        )

    def current_order():
        fresh = sheet_list_tree()
        expand_all_tree(fresh)
        bp = _sheet_children_by_parent(fresh)
        return [name for _, name in bp.get(parent_name, [])]

    before = current_order()
    after = before
    initial_order = list(before)
    moves_done = 0
    max_attempts = min_moves * 4
    attempts = 0
    while moves_done < min_moves and attempts < max_attempts:
        attempts += 1
        order = current_order()
        if len(order) < 2:
            break
        src_name = random.choice(order)
        others = [n for n in order if n != src_name]
        target_name = random.choice(others)

        fresh = sheet_list_tree()
        expand_all_tree(fresh)
        bp = _sheet_children_by_parent(fresh)
        kids = {name: node for node, name in bp.get(parent_name, [])}
        src_node = kids.get(src_name)
        tgt_node = kids.get(target_name)
        if src_node is None or tgt_node is None:
            continue
        try:
            sr = get_onscreen_rect(src_node)
            tr = get_onscreen_rect(tgt_node)
        except Exception as e:
            print(f"[sibling_reorder] bounds error: {e}")
            continue
        src_x, src_y = (sr.left + sr.right) // 2, (sr.top + sr.bottom) // 2
        dst_x, dst_y = clamp(tr.left + 10, tr.top - 4)

        print(f"[sibling_reorder] '{ascii_safe(src_name)}' -> above '{ascii_safe(target_name)}'")
        explicit_click(src_x, src_y)
        time.sleep(0.2)
        win32_mouse_drag(src_x, src_y, dst_x, dst_y)
        time.sleep(0.8)

        new_order = current_order()
        if new_order != order:
            after = new_order
            if new_order != initial_order:
                moves_done += 1
                print(f"[sibling_reorder] move {moves_done} registered (distinct from initial)")
            else:
                print("[sibling_reorder] move registered but restored initial order — continuing shuffle")
        else:
            print("[sibling_reorder] drag didn't register - retrying")

    if after == initial_order:
        cur = current_order()
        if len(cur) >= 2:
            fresh = sheet_list_tree()
            expand_all_tree(fresh)
            bp = _sheet_children_by_parent(fresh)
            kids = {name: node for node, name in bp.get(parent_name, [])}
            s_node = kids.get(cur[1])
            t_node = kids.get(cur[0])
            if s_node and t_node:
                try:
                    sr = get_onscreen_rect(s_node)
                    tr = get_onscreen_rect(t_node)
                    sx, sy = (sr.left + sr.right) // 2, (sr.top + sr.bottom) // 2
                    dx, dy = clamp(tr.left + 10, tr.top - 4)
                    explicit_click(sx, sy)
                    time.sleep(0.2)
                    win32_mouse_drag(sx, sy, dx, dy)
                    time.sleep(0.8)
                    after = current_order()
                except Exception:
                    pass

    if after == initial_order:
        raise RuntimeError("sibling reorder changed nothing - persistence check would be vacuous")
    return {"parent": parent_name, "before": initial_order, "after": after}


def capture_sheet_list_order(state: State, key: str) -> list:
    tree = sheet_list_tree()
    expand_all_tree(tree)
    order = []
    for node, parent in collect_leaf_sheets_with_parent(tree):
        order.append((parent, (node.Name or "").strip()))
    state.sheet_list_orders[key] = order
    print(f"[capture_order] '{key}': {len(order)} sheet(s)")
    return order


def verify_sheet_list_order(state: State, before_key: str) -> None:
    before = state.sheet_list_orders.get(before_key)
    if before is None:
        raise RuntimeError(f"No captured order under '{before_key}'")
    after = capture_sheet_list_order(state, before_key + "_after")

    failures = []
    if before != after:
        removed = [e for e in before if e not in after]
        added = [e for e in after if e not in before]
        failures.append(
            f"sheet order changed across close+reopen: "
            f"missing={ascii_safe(removed)}, unexpected={ascii_safe(added)}"
        )

    for title, expected_subset in state.new_sheet_target_subsets.items():
        match = next(
            ((parent, name) for parent, name in after if title.lower() in name.lower()),
            None,
        )
        if match is None:
            failures.append(f"'{title}': MISSING after reopen")
        elif (match[0] or "").strip().lower() != expected_subset.lower():
            failures.append(
                f"'{title}': found under '{match[0]}', expected '{expected_subset}'"
            )

    if failures:
        raise AssertionError("; ".join(failures))
    print(f"[verify_order] sheet order + subset placement persisted ({len(after)} sheet(s))")


# =========================================================================
# View Operations & Reordering
# =========================================================================

def open_sheet_by_title(state: State, title: str) -> None:
    tree = sheet_list_tree()
    match, sheets = _find_leaf_sheet_by_title(tree, title)
    if match is None:
        raise RuntimeError(
            f"Sheet '{title}' not found to open — found: "
            f"{[ascii_safe(n.Name) for n, _ in sheets]}"
        )
    r = get_onscreen_rect(match)
    cx, cy = (r.left + r.right) // 2, (r.top + r.bottom) // 2
    auto.Click(cx, cy)
    time.sleep(0.15)
    match.DoubleClick()

    deadline = time.time() + 2.0
    while time.time() < deadline:
        d = auto.WindowControl(searchDepth=3, ClassName="#32770")
        if d.Exists(0.2, 0):
            texts = [d.Name or ""]
            try:
                def collect_text(n, depth=0):
                    if depth > 4:
                        return
                    for c in n.GetChildren():
                        if c.ControlTypeName == "TextControl" and c.Name:
                            texts.append(c.Name)
                        collect_text(c, depth + 1)
                collect_text(d)
            except Exception:
                pass
            dialog_text = ascii_safe(" | ".join(t for t in texts if t))
            for button_name in ("OK", "Close", "Cancel", "No"):
                btn = d.ButtonControl(searchDepth=5, Name=button_name)
                if btn.Exists(0.3, 0):
                    btn.Click()
                    break
            else:
                d.SendKeys("{Escape}")
            time.sleep(0.5)
            invalid_hints = ("can't open", "cannot open", "invalid", "not found",
                             "read-only", "currently in use", "corrupt")
            if any(h in dialog_text.lower() for h in invalid_hints):
                raise RuntimeError(f"Sheet '{title}' failed to open: {dialog_text}")
            break
        time.sleep(0.1)

    dismiss_open_side_effect_dialogs()
    print(f"[open_sheet] opened '{ascii_safe(title)}'")


def _find_new_view_dialog():
    dlg = auto.WindowControl(searchDepth=4, SubName="New View / Shot Properties")
    if dlg.Exists(2.0, 0):
        return dlg
    dlg = auto.PaneControl(searchDepth=10, SubName="New View / Shot Properties")
    if dlg.Exists(1.0, 0):
        return dlg
    return None


def _find_new_view_name_edit():
    containers = []
    acad = autocad_window()
    if acad is not None and acad.Exists(2, 0):
        containers.append(acad.WindowControl(searchDepth=10, SubName="New View"))
    containers.append(auto.WindowControl(searchDepth=10, SubName="New View"))
    for dlg in containers:
        try:
            if not dlg.Exists(1.0, 0):
                continue
            edit = dlg.EditControl(searchDepth=12)
            if edit.Exists(1.0, 0):
                return edit
        except Exception:
            continue
    return None


def create_views(state: State, kinds: list[str]) -> list[str]:
    run_command("VIEW")
    wait_for_dialog("View Manager")
    vm = find_dialog("View Manager")
    if vm is None:
        raise RuntimeError("View Manager dialog not found")
    click_dialog_named(vm, "Layout Views")
    time.sleep(0.3)

    created = []
    for kind in kinds:
        click_dialog_named(vm, "New...")
        wait_for_dialog("New View / Shot Properties")
        _type_random_view_name(state)
        if kind == "window":
            _define_view_window_with_fallback()
        else:
            dlg = _find_new_view_dialog()
            if dlg is None:
                raise RuntimeError("New View / Shot Properties dialog not found")
            click_dialog_named(dlg, "Current display")
        _click_ok_in_new_view_retry_on_duplicate(state)
        created.append(state.view_names[-1])
        time.sleep(0.5)

    click_dialog_named(vm, "OK")
    time.sleep(0.5)
    print(f"[create_views] created {len(created)} view(s): {created}")
    return created


def _type_random_view_name(state: State) -> str:
    name = _rand_name(state, "view")
    edit = _find_new_view_name_edit()
    if edit is not None:
        try:
            edit.Click()
            time.sleep(0.1)
            auto.SendKeys("{Ctrl}a", waitTime=0.05)
            auto.SendKeys(name, waitTime=0.05)
        except Exception:
            auto.SendKeys(name, waitTime=0.05)
    else:
        auto.SendKeys(name, waitTime=0.05)
    state.view_names.append(name)
    print(f"[view_name] typing: {name}")
    return name


def _click_ok_in_new_view_retry_on_duplicate(state: State) -> None:
    for attempt in range(5):
        dlg = auto.WindowControl(searchDepth=4, SubName="New View")
        if not dlg.Exists(3.0, 0):
            return
        ok_btn = dlg.ButtonControl(searchDepth=12, Name="OK")
        if not ok_btn.Exists(2.0, 0):
            raise RuntimeError("OK button not found in New View dialog")
        try:
            dlg.SetActive()
        except Exception:
            pass
        click_ctrl(ok_btn)
        time.sleep(0.8)

        if not auto.WindowControl(searchDepth=4, SubName="New View").Exists(0.4, 0):
            return

        warn = None
        for hint in ("already exists", "duplicate", "Invalid", "valid"):
            w = auto.WindowControl(searchDepth=4, SubName=hint)
            if w.Exists(0.3, 0):
                warn = w
                break
        if warn is not None:
            warn_ok = warn.ButtonControl(Name="OK")
            if warn_ok.Exists(0.5, 0):
                click_ctrl(warn_ok)
            time.sleep(0.5)

        auto.SendKeys("{Ctrl}a", waitTime=0.05)
        time.sleep(0.15)
        new_name = _rand_name(state, "view")
        auto.SendKeys(new_name, waitTime=0.05)
        state.view_names[-1] = new_name
        print(f"[view_ok_retry] retyped as {new_name!r}")
        time.sleep(0.3)

    raise RuntimeError("Could not save New View after 5 retries")


def _define_view_window_with_fallback() -> None:
    dlg = _find_new_view_dialog()
    if dlg is None:
        raise RuntimeError("New View / Shot Properties dialog not found")
    click_dialog_named(dlg, "Define window")
    time.sleep(0.5)

    main = autocad_window()
    if main is None:
        raise RuntimeError("AutoCAD window not found for canvas picks")
    r = main.BoundingRectangle
    w, h = r.right - r.left, r.bottom - r.top
    x1, y1 = r.left + int(w * 0.45), r.top + int(h * 0.45)
    x2, y2 = r.left + int(w * 0.62), r.top + int(h * 0.62)

    for pick_attempt in range(3):
        auto.Click(x1, y1)
        time.sleep(0.2)
        auto.Click(x2, y2)
        time.sleep(0.2)
        auto.SendKeys("{space}", waitTime=0.05)
        time.sleep(0.5)
        if _find_new_view_dialog() is not None:
            return
        print(f"[define_view_window] pick attempt {pick_attempt + 1} didn't complete — retrying")

    print("[define_view_window] window pick never completed — falling back to 'Current display'")
    auto.SendKeys("{Escape}", waitTime=0.1)
    time.sleep(0.3)
    auto.SendKeys("{Escape}", waitTime=0.1)
    time.sleep(0.3)
    dlg = _find_new_view_dialog()
    if dlg is None:
        raise RuntimeError("New View dialog not found after recovering from window pick")
    click_dialog_named(dlg, "Current display")


def save_drawing() -> None:
    run_command("QSAVE")
    time.sleep(1.5)
    dlg = auto.WindowControl(searchDepth=6, SubName="Save Drawing As")
    if dlg.Exists(1.0, 0):
        cancel = dlg.ButtonControl(searchDepth=6, Name="Cancel")
        if cancel.Exists(1.0, 0):
            click_ctrl(cancel)
        raise RuntimeError("'Save Drawing As' appeared — open drawing has no file name")
    print("[save_drawing] saved")


def reorder_random_views(state: State, min_n: int = 2, max_n: int = 4) -> None:
    tree = sheet_views_tree()
    expand_all_tree(tree)

    def snapshot():
        walked = list(walk_sheet_views_tree(tree))
        views = [(it, parent, depth) for it, parent, depth in walked if is_view_leaf(it)]
        cats: dict = {}
        for it, parent, depth in walked:
            if not is_view_leaf(it):
                cats.setdefault(depth, []).append((it, parent, depth))
        return views, cats

    views, _ = snapshot()
    if not views:
        raise RuntimeError("No view leaves in Sheet Views tree")

    target_n = min(max_n, max(min_n, math.ceil(len(views) / 2)))
    print(f"[reorder_views] {len(views)} view(s); target {target_n} reorder(s)")

    tree_rect = tree.BoundingRectangle

    def clamp(x, y, margin=4):
        return (
            min(max(x, tree_rect.left + margin), tree_rect.right - margin),
            min(max(y, tree_rect.top + margin), tree_rect.bottom - margin),
        )

    decisions = []
    reordered = set()
    max_attempts = max(target_n, len(views)) * 3
    attempts = 0
    while len(decisions) < target_n and attempts < max_attempts:
        attempts += 1
        cur_views, cats_by_depth = snapshot()
        candidates = [v for v in cur_views if (v[0].Name or "").strip() not in reordered]
        if not candidates:
            break
        view, parent_name, view_depth = random.choice(candidates)
        view_name = "<unknown>"
        try:
            try:
                view_name = (view.Name or "").strip()
            except Exception:
                pass
            try:
                r = view.BoundingRectangle
                if r.width() == 0 or r.height() == 0:
                    continue
                src_x, src_y = (r.left + r.right) // 2, (r.top + r.bottom) // 2
            except Exception:
                continue

            parent_depth = view_depth - 1
            cats_at_parent_depth = cats_by_depth.get(parent_depth, [])
            parent_item = None
            for cat_it, _, _ in cats_at_parent_depth:
                if (cat_it.Name or "").strip() == parent_name:
                    parent_item = cat_it
                    break
            siblings = [
                c for c in cats_at_parent_depth
                if (c[0].Name or "").strip() not in ("", parent_name)
            ]

            if parent_item is None and not siblings:
                print(f"[reorder_views] skip '{view_name}': at root with no sibling categories")
                continue

            if siblings and (parent_item is None or random.random() < 0.5):
                action = "into_sibling"
                target_cat, _, _ = random.choice(siblings)
                tr = target_cat.BoundingRectangle
                dst_x = (tr.left + tr.right) // 2
                row_height = tr.bottom - tr.top
                dst_y = tr.top + int(row_height * 0.85)
                target_name = (target_cat.Name or "").strip()
            elif parent_item is not None:
                action = "above_parent"
                pr = parent_item.BoundingRectangle
                dst_x = pr.left + 10
                dst_y = pr.top - 4
                target_name = parent_name
            else:
                continue

            dst_x, dst_y = clamp(dst_x, dst_y)
            print(f"[reorder_views] '{view_name}' (parent={parent_name!r}) -> {action} target={target_name!r}")

            auto.Click(src_x, src_y)
            time.sleep(0.3)
            win32_mouse_drag(src_x, src_y, dst_x, dst_y)
            time.sleep(0.6)

            decisions.append({
                "view": view_name,
                "original_parent": parent_name,
                "action": action,
                "target": target_name,
            })
            reordered.add(view_name)
        except Exception as e:
            print(f"[reorder_views] iter error ({type(e).__name__}: {e})")
            time.sleep(0.5)
            continue

    if not decisions:
        raise RuntimeError("No views were successfully reordered")
    state.reorder_decisions = decisions
    print(f"[reorder_views] recorded {len(decisions)} reorder(s)")


def verify_views_order(state: State) -> None:
    decisions = state.reorder_decisions
    if not decisions:
        raise RuntimeError("No reorder decisions recorded")
    tree = sheet_views_tree()
    expand_all_tree(tree)

    current_parents = {}
    for it, parent, depth in walk_sheet_views_tree(tree):
        if is_view_leaf(it):
            current_parents[(it.Name or "").strip()] = parent

    failures = []
    for d in decisions:
        view = d["view"]
        current_parent = current_parents.get(view)
        if current_parent is None:
            failures.append(
                f"view '{view}' missing after reopen (was under '{d['original_parent']}')"
            )
        elif current_parent == d["original_parent"]:
            failures.append(
                f"view '{view}' still under original parent '{d['original_parent']}'"
            )
    if failures:
        raise AssertionError(
            f"view order verification FAILED ({len(failures)}/{len(decisions)} didn't stick): "
            + "; ".join(failures)
        )
    print(f"[verify_views] all {len(decisions)} view reorder(s) persisted")


# =========================================================================
# Reopen & File-level Persistence Validation
# =========================================================================

def load_dst_via_command_line(dst_path: Path) -> None:
    cmd_seq([
        "FILEDIA", "0",
        "OPENSHEETSET", f'"{dst_path}"',
        "FILEDIA", "1",
    ])
    time.sleep(3.0)


def capture_dst_path(state: State, key: str, folder: Path) -> None:
    name = state.last_sheet_set_name
    displayed = read_active_sheet_set_name(set_name=name)
    if not displayed:
        raise RuntimeError("No sheet set name could be read from the SSM")
    path = folder / f"{displayed}.dst"
    state.captured_paths[key] = {"displayed_name": displayed, "path": str(path)}
    print(f"[capture_dst] '{key}': {ascii_safe(path)}")


def close_sheet_set(state: State) -> None:
    right_click_root(state)
    click_open_context_menu_item("Close Sheet Set")
    time.sleep(2)


def reopen_sheet_set(state: State, key: str, seconds: int = 5) -> None:
    info = state.captured_paths.get(key)
    if not info or not info.get("path"):
        raise RuntimeError(f"No captured sheet set path under '{key}'")
    print(f"[reopen] waiting {seconds}s before reopening '{ascii_safe(info['displayed_name'])}'")
    time.sleep(seconds)
    load_dst_via_command_line(Path(info["path"]))
    dismiss_sheet_set_manager_error()
    deadline = time.time() + 10
    while not read_active_sheet_set_name() and time.time() < deadline:
        time.sleep(0.5)
    if not read_active_sheet_set_name():
        raise RuntimeError(f"SSM shows no sheet set loaded after reopening '{info['path']}'")
