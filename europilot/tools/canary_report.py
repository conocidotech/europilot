#!/usr/bin/env python3
"""EUROPILOT-77: turn upstream_sync.py output into the nightly canary's job summary.

  python europilot/tools/upstream_sync.py <ref> --skip-tests ... > sync.log; echo $? > sync.exit
  python europilot/tools/canary_report.py sync.log <sync-exit> <upstream-sha> >> "$GITHUB_STEP_SUMMARY"

Exit 0 when the stack applied cleanly (sync exit 3 or 4 under --skip-tests: applied,
no base move), 2 when it did not (sync exit 2: conflicts), 1 = NOT MEASURED (sync
exit 1, or output we cannot read). Each conflicting file is marked with whether it
is a listed touchpoint in UPSTREAM_TOUCHPOINTS.md: an unlisted one means the budget
meter missed something.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIST_FILE = ROOT / "europilot/UPSTREAM_TOUCHPOINTS.md"
ROW = re.compile(r"^\|\s*`([^`]+)`\s*\|")
RENAMED = re.compile(r"gevolgd:\s+(\S+)\s+->\s+(\S+)")
LINE = re.compile(r"^\s+(conflict|geweigerd)\s+(\S+)\s*$")
CLEAN_EXITS = (3, 4)   # --skip-tests: applied (3 = regeneration needs the comma, 4 = stopped before tests)


def listed(text: str) -> set[str]:
    return {m.group(1) for line in text.splitlines() if (m := ROW.match(line))}


def parse(log: str) -> list[tuple[str, str]]:
    return [(m.group(1), m.group(2)) for line in log.splitlines() if (m := LINE.match(line))]


def report(log: str, sync_exit: int, upstream: str, touchpoints: set[str]) -> tuple[int, str]:
    head = f"## Upstream rebase canary — openpilot master `{upstream[:10]}`\n\n"
    if sync_exit in CLEAN_EXITS:
        return 0, head + "✅ Our stack applies cleanly on upstream master.\n"
    files = parse(log)
    if sync_exit != 2 or not files:
        return 1, head + f"⚠️ NOT MEASURED (sync exit {sync_exit}). Output:\n\n```\n{log[-3000:]}\n```\n"
    renamed = {m.group(2): m.group(1) for m in RENAMED.finditer(log)}   # new -> old (our listed path)
    rows = []
    for kind, p in files:
        what = "3-way conflict" if kind == "conflict" else "patch rejected"
        old = renamed.get(p)
        if p in touchpoints:
            tp = "yes"
        elif old in touchpoints:
            tp = f"yes, as `{old}` (renamed upstream)"
        else:
            tp = "**NO — not in UPSTREAM_TOUCHPOINTS.md**"
        rows.append(f"| `{p}` | {what} | {tp} |")
    note = ""
    if any(k == "geweigerd" for k, _ in files):
        note = ("\n\n`git apply` is all-or-nothing: with a rejected file NOTHING was applied, "
                + "so the other files have not been tried yet.")
    table = "| File | Kind | Listed touchpoint |\n|---|---|---|\n" + "\n".join(rows)
    return 2, head + f"❌ The stack no longer applies cleanly: {len(files)} file(s).\n\n" + table + note + "\n"


def main(argv: list[str]) -> int:
    try:
        log = Path(argv[1]).read_text()
        sync_exit = int(argv[2])
        upstream = argv[3]
        touchpoints = listed(LIST_FILE.read_text())
    except (IndexError, ValueError, OSError) as e:
        print(f"NOT MEASURED: {e}", file=sys.stderr)
        return 1
    code, md = report(log, sync_exit, upstream, touchpoints)
    print(md)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
