#!/usr/bin/env python3
"""EUROPILOT-10: measure how many upstream openpilot files we modify.

Every upstream file we change is a future merge conflict. This compares the
working tree with the pinned upstream base (europilot/UPSTREAM_BASE) and checks
that each MODIFIED upstream file is listed in europilot/UPSTREAM_TOUCHPOINTS.md.
New files we add are not touchpoints (upstream cannot conflict with them).

Exit 0 = within budget, 2 = an unlisted touchpoint (or a stale list entry),
1 = NOT MEASURED (base commit missing, git failed). A failed measurement is
never reported as "within budget".
"""

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE_FILE = ROOT / "europilot/UPSTREAM_BASE"
LIST_FILE = ROOT / "europilot/UPSTREAM_TOUCHPOINTS.md"
# our own trees: not upstream code
OURS = ("europilot/", "gateway/", ".github/")
ROW = re.compile(r"^\|\s*`([^`]+)`\s*\|")


def git(*args: str) -> str:
  return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout


def same_blob(base: str, path: str) -> bool:
  r = subprocess.run(["git", "rev-parse", f"{base}:{path}", f"HEAD:{path}"], cwd=ROOT, capture_output=True, text=True)
  ids = r.stdout.split()
  return r.returncode == 0 and len(ids) == 2 and ids[0] == ids[1]


def modified_upstream_files(base: str) -> dict[str, tuple[int, int]]:
  out = git("diff", "--diff-filter=M", "--numstat", base, "--", ".")
  files = {}
  for line in out.splitlines():
    added, removed, path = line.split("\t", 2)
    if path.startswith(OURS):
      continue
    if added == "-" and same_blob(base, path):
      # A binary that is byte-identical in git but shows as modified in the worktree:
      # an LFS file in a checkout without git-lfs (seen in CI on v1.0). Not a touchpoint.
      continue
    files[path] = (int(added) if added != "-" else 0, int(removed) if removed != "-" else 0)
  return files


def listed_files(text: str) -> set[str]:
  return {m.group(1) for line in text.splitlines() if (m := ROW.match(line))}


def main() -> int:
  try:
    # upstream_sync.py measures a candidate base before it is written (EUROPILOT-76)
    base = os.environ.get("UPSTREAM_BASE_OVERRIDE") or BASE_FILE.read_text().strip()
    git("cat-file", "-e", f"{base}^{{commit}}")
    files = modified_upstream_files(base)
  except (OSError, subprocess.CalledProcessError) as e:
    detail = getattr(e, "stderr", "") or str(e)
    hint = "git fetch --depth=1 origin $(cat europilot/UPSTREAM_BASE)"
    print(f"NIET GEMETEN: upstream-basis niet te lezen ({detail.strip()}). Haal de basis-commit op: {hint}", file=sys.stderr)
    return 1

  listed = listed_files(LIST_FILE.read_text())
  unlisted = sorted(set(files) - listed)
  stale = sorted(listed - set(files))
  lines = sum(a + r for a, r in files.values())
  print(f"upstream-basis {base[:10]}: {len(files)} gewijzigde upstream-bestanden, {lines} regels; {len(listed)} in de lijst")
  for path in unlisted:
    a, r = files[path]
    print(f"  NIEUW TOUCHPOINT (niet in UPSTREAM_TOUCHPOINTS.md): {path} (+{a}/-{r})")
  for path in stale:
    print(f"  VERVALLEN REGEL (raakt upstream niet meer): {path}")
  return 2 if unlisted or stale else 0


if __name__ == "__main__":
  sys.exit(main())
