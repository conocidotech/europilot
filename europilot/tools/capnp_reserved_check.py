#!/usr/bin/env python3
"""EUROPILOT-10 criterion 5: log.capnp may only RENAME customReservedN fields.

Upstream's own rule above the customReservedN block in log.capnp: change the
name of the field and the struct, never the ID (@107...) and never which struct
it points to. "Which struct" is the capnp type id: our renamed struct in
custom.capnp must keep the @0x... id of the CustomReservedN it replaces.

This compares log.capnp and custom.capnp with the pinned upstream base and
reports every other change in log.capnp (a new field, a changed ID, a changed
type, any non-comment edit) as a violation.

Exit 0 = only sanctioned renames, 2 = violation, 1 = NOT MEASURED (base missing,
git failed, a file could not be parsed). A failed measurement is never "clean".
"""

import difflib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE_FILE = ROOT / "europilot/UPSTREAM_BASE"
LOG = "openpilot/cereal/log.capnp"
CUSTOM = "openpilot/cereal/custom.capnp"

FIELD = re.compile(r"^\s*(\w+)\s+@(\d+)\s*:\s*Custom\.(\w+)\s*;")
STRUCT = re.compile(r"^\s*struct\s+(\w+)\s+@(0x[0-9a-fA-F]+)")


def struct_ids(src: str) -> dict[str, str]:
    """struct name -> capnp type id."""
    return {m.group(1): m.group(2).lower() for m in map(STRUCT.match, src.splitlines()) if m}


def _code(line: str) -> str:
    return line.split("#", 1)[0].strip()


def violations(up_log: str, our_log: str, up_custom: str, our_custom: str) -> list[str]:
    up_ids, our_ids = struct_ids(up_custom), struct_ids(our_custom)
    removed, added = [], []
    for d in difflib.ndiff(up_log.splitlines(), our_log.splitlines()):
        if d[:2] in ("- ", "+ ") and _code(d[2:]):
            (removed if d[0] == "-" else added).append(d[2:])

    out = []
    renamed_from = {}   # ordinal -> upstream reserved struct
    for line in removed:
        m = FIELD.match(line)
        if not m or not m.group(1).startswith("customReserved") or not m.group(3).startswith("CustomReserved"):
            out.append(f"upstream line removed/changed: {line.strip()}")
            continue
        renamed_from[m.group(2)] = m.group(3)
    for line in added:
        m = FIELD.match(line)
        if not m:
            out.append(f"line added that is not a reserved-field rename: {line.strip()}")
            continue
        ordinal, target = m.group(2), m.group(3)
        if ordinal not in renamed_from:
            out.append(f"new field or changed ID @{ordinal}: {line.strip()}")
            continue
        reserved = renamed_from.pop(ordinal)
        want, got = up_ids.get(reserved), our_ids.get(target)
        if want is None or got != want:
            out.append(f"@{ordinal} points to Custom.{target} ({got}), not to the struct of {reserved} ({want})")
    for ordinal, reserved in renamed_from.items():
        out.append(f"{reserved} @{ordinal} removed without a rename")
    return out


def main() -> int:
    try:
        base = BASE_FILE.read_text().strip()

        def at_base(path: str) -> str:
            return subprocess.run(["git", "show", f"{base}:{path}"], cwd=ROOT, check=True,
                                  capture_output=True, text=True).stdout

        up_log, up_custom = at_base(LOG), at_base(CUSTOM)
        our_log, our_custom = (ROOT / LOG).read_text(), (ROOT / CUSTOM).read_text()
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"NOT MEASURED: {e}", file=sys.stderr)
        return 1
    if not struct_ids(up_custom) or "customReserved0" not in up_log:
        print("NOT MEASURED: upstream schema not recognised", file=sys.stderr)
        return 1
    found = violations(up_log, our_log, up_custom, our_custom)
    if found:
        print("log.capnp changes beyond renaming customReservedN (EUROPILOT-10 criterion 5):")
        for v in found:
            print(f"  {v}")
        return 2
    n = sum(1 for d in difflib.ndiff(up_log.splitlines(), our_log.splitlines()) if d.startswith("+ ") and _code(d[2:]))
    print(f"log.capnp: {n} customReservedN field(s) renamed, IDs and struct type ids unchanged")
    return 0


if __name__ == "__main__":
    sys.exit(main())
