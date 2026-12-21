"""
run_journey.py — Full Sheet Set Manager journey runner, per example template.

Part of: auto-cad-sheetsetlistjourney-view
Drives end-to-end journey across AutoCAD example templates:
Wizard -> Sheets Creation -> Nesting Drag -> Sibling Reorder -> Views Creation (Unequal Split Rule) ->
View Reorder -> Close -> Reopen -> Full Persistence Verification.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import ssm_lib as lib


def plan_view_kinds(total: int) -> list[str]:
    """The view creation rule: total views (default 8).
    Both 'current' (Current display) and 'window' (Define window) must have >=2,
    and their count MUST be unequal, with which side has more chosen at random.
    """
    if total < 5:
        print(f"[views] total={total} cannot satisfy 'each kind >=2, unequal' — clamping to 5")
        total = 5
    choices = [a for a in range(2, total - 1) if a != total - a]
    a = random.choice(choices)
    kinds = ["current"] * a + ["window"] * (total - a)
    if random.random() < 0.5:
        kinds = ["window"] * a + ["current"] * (total - a)
    random.shuffle(kinds)
    print(f"[views] plan: {kinds.count('current')} Current display + "
          f"{kinds.count('window')} Define window (unequal split)")
    return kinds


def plan_subset_assignment(subsets: list[str], n: int) -> list[str]:
    """Distributes n sheets over subsets so that the first subset gets >=3 sheets
    (to enable sibling reordering), with remaining sheets distributed round-robin.
    """
    if not subsets:
        return []
    assign: list[str] = []
    first = subsets[0]
    for i in range(min(3, n)):
        assign.append(first)
    others = subsets[1:] if len(subsets) > 1 else [first]
    for j in range(len(assign), n):
        assign.append(others[(j - len(assign)) % len(others)])
    return assign


def run_template(state: lib.State, template: str, idx: int, total: int,
                 args, scratch: Path) -> None:
    print(f"\n=== template {idx + 1}/{total}: {template} ===")

    # 1. Create sheet set via wizard
    lib.finish_wizard_for_template(state, template)
    tree = lib.sheet_list_tree()
    subsets = lib.discover_subset_names(tree, state.last_sheet_set_name)
    print(f"[template] {len(subsets)} subset(s): {subsets}")

    # 2. Create N sheets (first 2 with editor open, rest unchecked)
    n = args.sheets
    for i in range(n):
        lib.right_click_root(state)
        time.sleep(0.5)
        lib.click_open_context_menu_item("New Sheet...")
        if not subsets:
            lib.handle_blank_template_sheet_picker()
        lib.wait_for_dialog("New Sheet")
        lib.create_new_sheet(state, open_in_editor=(i < 2))
        time.sleep(1.5)

    # 3. Drag sheets into subsets (nesting reorder)
    if subsets:
        assignment = plan_subset_assignment(subsets, n)
        for title, subset in zip(state.new_sheet_titles, assignment):
            lib.drag_sheet_into_subset(state, title, subset)
            time.sleep(1)

    # 4. Sibling reorder within one level (same-level reorder)
    lib.reorder_sheets_sibling(state)

    # 5. Open drawing, ensure paper space, create views
    lib.open_sheet_by_title(state, state.new_sheet_titles[-1])
    lib.run_command("._PSPACE")
    time.sleep(1)
    kinds = plan_view_kinds(args.views)
    lib.create_views(state, kinds)
    lib.save_drawing()

    # 6. Reorder views in Sheet Views pane
    lib.switch_to_sheet_views()
    lib.expand_all_tree(lib.sheet_views_tree())
    lib.click_view_by_category()
    lib.reorder_random_views(state)

    # 7. Capture state, close, reopen
    key = f"t{idx}"
    lib.capture_sheet_list_order(state, key)
    lib.capture_dst_path(state, key, scratch)
    lib.close_sheet_set(state)
    lib.reopen_sheet_set(state, key, seconds=5)

    # 8. Verify persistence
    lib.switch_to_sheet_views()
    lib.expand_all_tree(lib.sheet_views_tree())
    lib.click_view_by_category()
    lib.verify_views_order(state)
    lib.verify_sheet_list_order(state, key)

    print(f"[template] '{template}': PASSED")


def cleanup_template(state: lib.State, template: str) -> None:
    for attempt in range(2):
        try:
            lib.dismiss_any_stray_dialogs()
            if state.last_sheet_set_name:
                lib.close_sheet_set(state)
            return
        except Exception as e:
            if attempt == 0:
                time.sleep(2)
            else:
                print(f"[cleanup] '{template}': close failed (non-fatal) - {e}")


def main() -> int:
    parser = argparse.ArgumentParser(description="AutoCAD Sheet Set & View Automation Journey Runner")
    parser.add_argument("--sheets", type=int, default=5,
                        help="sheets to create per template (default 5)")
    parser.add_argument("--views", type=int, default=8,
                        help="views to create per sheet (default 8; each kind >=2, unequal split)")
    parser.add_argument("--templates", type=str, default="all",
                        help="'all' or comma-separated filter substrings")
    parser.add_argument("--scratch", type=str, default="",
                        help="scratch folder for created .dst files (default %%LOCALAPPDATA%%/autocad-sheetset-journey/scratch)")
    parser.add_argument("--no-launch", action="store_true",
                        help="fail if AutoCAD is not running instead of launching it")
    args = parser.parse_args()

    if args.no_launch and not lib.find_acad_hwnds():
        print("AutoCAD is not running and --no-launch was given.")
        return 2

    scratch = Path(args.scratch) if args.scratch else (
        Path.home() / "AppData" / "Local" / "autocad-sheetset-journey" / "scratch"
    )
    scratch.mkdir(parents=True, exist_ok=True)
    print(f"[scratch] {scratch}")

    state = lib.State()
    how = lib.attach_or_launch()
    print(f"[autocad] {how}")
    lib.new_drawing()
    lib.run_command("SSM")
    time.sleep(1)

    lib.open_wizard_to_example_page(scratch)
    templates = lib.discover_templates()
    print(f"[discovery] {len(templates)} template(s): {templates}")
    if args.templates != "all":
        wanted = [t.strip().lower() for t in args.templates.split(",") if t.strip()]
        templates = [t for t in templates
                     if any(w in t.lower() for w in wanted)]
        if not templates:
            print(f"No template matches {args.templates!r}")
            return 2
        print(f"[discovery] filtered to: {templates}")

    results: list[dict] = []
    for idx, template in enumerate(templates):
        entry = {"template": template, "status": None, "error": None,
                 "sheets": args.sheets, "views": args.views}
        state = lib.State()
        try:
            if idx > 0:
                lib.open_wizard_to_example_page(scratch)
            run_template(state, template, idx, len(templates), args, scratch)
            entry["status"] = "passed"
        except Exception as e:
            entry["status"] = "failed"
            entry["error"] = f"{type(e).__name__}: {e}"
            print(f"[template] '{template}': FAILED - {entry['error']}")
        finally:
            cleanup_template(state, template)
        results.append(entry)

    passed = sum(1 for r in results if r["status"] == "passed")
    print(f"\n===== journey summary: {passed}/{len(results)} template(s) passed =====")
    for r in results:
        mark = "PASS" if r["status"] == "passed" else "FAIL"
        print(f"  [{mark}] {r['template']}" + (f"  ({r['error']})" if r["error"] else ""))

    report_path = scratch / "journey_report.json"
    report_path.write_text(json.dumps(results, indent=2, ensure_ascii=False),
                           encoding="utf-8")
    print(f"[report] {report_path}")
    return 0 if passed == len(results) and results else 1


if __name__ == "__main__":
    sys.exit(main())
