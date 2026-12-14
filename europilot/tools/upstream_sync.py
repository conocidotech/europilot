#!/usr/bin/env python3
"""Replay the europilot stack on an upstream openpilot release (EUROPILOT-76).

  python europilot/tools/upstream_sync.py <upstream-ref> [--worktree=DIR] [--ours=master]
                                          [--skip-tests] [--keep]

What it does, in order -- and why it is not a `git rebase`:

  Our history merges upstream (``Merge openpilot v0.11.2 into europilot``); replaying
  70+ commits one by one already conflicts on the first one (the README), long before
  anything interesting. What matters is the *net* change we carry on top of upstream,
  and that is exactly ``git diff <UPSTREAM_BASE> <ours>``. So:

  1. A new branch ``sync/<ref>`` in its own worktree, starting at the upstream ref.
     Master and your checkout are never touched.
  2. Our net diff is applied with a 3-way merge (``git apply -3``), minus the
     generated files (GENERATED below): those take upstream's version and are then
     regenerated, never hand-merged.
  3. Conflicts are reported per file (exit 2). Nothing is committed then; resolve in
     the worktree, or fix the stack on master and run again.
  4. Without conflicts: the regeneration commands run, then the europilot tests and the
     touchpoint meter against the NEW base. Only when all of that is green is
     ``europilot/UPSTREAM_BASE`` moved to the upstream commit (exit 0).

Exit codes: 0 green, base moved · 2 conflicts · 3 regeneration failed · 4 tests or
meter red (base NOT moved) · 1 not measured (bad ref, git error).
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE_FILE = "europilot/UPSTREAM_BASE"

# Generated files: take upstream's copy, then regenerate. (path, command run in the worktree)
GENERATED = [
  ("openpilot/selfdrive/ui/translations/app.pot",
   [sys.executable, "openpilot/selfdrive/ui/translations/update_translations.py"]),
  ("uv.lock", ["uv", "lock"]),
]


def git(*args: str, cwd: Path = ROOT, check: bool = True, stdin: str | None = None) -> subprocess.CompletedProcess:
  return subprocess.run(["git", *args], cwd=cwd, check=check, text=True, capture_output=True, input=stdin)


def commit(wt: Path, msg: str) -> None:
  """Commit in the sync worktree; falls back to a tool identity when git has none configured."""
  ident = [] if git("config", "user.email", cwd=wt, check=False).stdout.strip() else \
    ["-c", "user.name=europilot upstream_sync", "-c", "user.email=upstream-sync@europilot.invalid"]
  r = git(*ident, "commit", "-q", "--no-verify", "--allow-empty", "-m", msg, cwd=wt, check=False)
  if r.returncode != 0:
    raise SystemExit(f"NIET GEMETEN: commit in {wt} mislukt: {r.stderr.strip()}")


def conflicted(wt: Path) -> list[str]:
  out = git("diff", "--name-only", "--diff-filter=U", cwd=wt).stdout
  return sorted(set(out.split()))


def rejected_paths(stderr: str) -> list[str]:
  """Paths git apply could not even 3-way (no blob, binary, deleted upstream)."""
  out = []
  for line in stderr.splitlines():
    if line.startswith("error: patch failed: "):
      out.append(line.split(": ", 2)[2].rsplit(":", 1)[0])
    elif line.startswith("error: ") and ": does not exist in index" in line:
      out.append(line[len("error: "):].split(":")[0])
  return sorted(set(out))


def upstream_renames(base: str, target: str) -> dict[str, str]:
  """old path -> new path for files upstream renamed between base and target."""
  out = git("diff", "-M", "--name-status", "--diff-filter=R", base, target).stdout
  ren = {}
  for line in out.splitlines():
    parts = line.split("\t")
    if len(parts) == 3:
      ren[parts[1]] = parts[2]
  return ren


def retarget(patch: str, renames: dict[str, str]) -> tuple[str, list[str]]:
  """Point our hunks for an upstream-renamed file at its new path.

  `git apply -3` merges on blob ids (--full-index), not on paths, so moving the
  a/ and b/ headers is all it takes for the 3-way merge to land in the new file.
  """
  moved = []
  for old, new in renames.items():
    hdr = f"diff --git a/{old} b/{old}\n"
    if hdr not in patch:
      continue
    patch = patch.replace(hdr, f"diff --git a/{new} b/{new}\n")
    patch = patch.replace(f"\n--- a/{old}\n", f"\n--- a/{new}\n").replace(f"\n+++ b/{old}\n", f"\n+++ b/{new}\n")
    moved.append(f"{old} -> {new}")
  return patch, moved


def main(argv: list[str] | None = None) -> int:
  ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  ap.add_argument("ref", help="upstream release tag or commit, e.g. v0.11.3")
  ap.add_argument("--ours", default="master", help="our branch whose net diff is replayed (default master)")
  ap.add_argument("--worktree", help="where to put the sync worktree (default ../europilot-sync-<ref>)")
  ap.add_argument("--skip-tests", action="store_true", help="stop after apply + regenerate (no base move)")
  ap.add_argument("--keep", action="store_true", help="keep an existing sync branch/worktree instead of refusing")
  a = ap.parse_args(argv)

  try:
    base = (ROOT / BASE_FILE).read_text().strip()
    target = git("rev-parse", "--verify", f"{a.ref}^{{commit}}").stdout.strip()
    ours = git("rev-parse", "--verify", f"{a.ours}^{{commit}}").stdout.strip()
    git("merge-base", "--is-ancestor", base, target)
  except subprocess.CalledProcessError as e:
    print(f"NIET GEMETEN: {e.stderr.strip() or e}  (is de upstream-ref opgehaald, en ligt hij ná de basis?)",
          file=sys.stderr)
    return 1

  safe = a.ref.replace("/", "-")
  branch = f"sync/{safe}"
  wt = Path(a.worktree) if a.worktree else ROOT.parent / f"europilot-sync-{safe}"
  if wt.exists() and not a.keep:
    print(f"NIET GEMETEN: {wt} bestaat al; ruim op (git worktree remove {wt}) of gebruik --keep", file=sys.stderr)
    return 1
  if not wt.exists():
    git("worktree", "add", "-f", "-B", branch, str(wt), target)
  print(f"basis {base[:10]} -> upstream {a.ref} ({target[:10]}); onze stapel = diff {base[:10]}..{ours[:10]}")
  print(f"worktree {wt} op {branch}")

  gen_paths = [p for p, _ in GENERATED]
  excludes = [f":(exclude){p}" for p in gen_paths]
  # Files we deleted stay deleted, also when upstream changed them since (a delete/modify
  # makes `git apply` refuse the WHOLE patch -- it is atomic -- so they go separately).
  deleted = git("diff", "--name-only", "--diff-filter=D", base, ours, "--", ".", *excludes).stdout.split()
  upstream_touched = set(git("diff", "--name-only", base, target, "--", *deleted).stdout.split()) if deleted else set()
  for p in deleted:
    git("rm", "-q", "--ignore-unmatch", "--", p, cwd=wt)
    if p in upstream_touched:
      print(f"  verwijderd ondanks upstream-wijziging: {p}")
  patch = git("diff", "--binary", "--full-index", "--diff-filter=d", base, ours, "--", ".", *excludes).stdout
  patch, moved = retarget(patch, upstream_renames(base, target))
  for m in moved:
    print(f"  hernoemd door upstream, gevolgd: {m}")
  applied = git("apply", "-3", "--index", "--whitespace=nowarn", cwd=wt, check=False, stdin=patch)
  conf = conflicted(wt)
  rej = rejected_paths(applied.stderr)
  if rej:
    # git apply is all-or-nothing: one refusal hides every other conflict. Apply the
    # rest once more so the report counts them too (still nothing is committed).
    rest = git("apply", "-3", "--index", "--whitespace=nowarn", *(f"--exclude={p}" for p in rej),
               cwd=wt, check=False, stdin=patch)
    conf = conflicted(wt)
    rej = sorted(set(rej) | set(rejected_paths(rest.stderr)))
  if conf or rej or applied.returncode != 0:
    # git apply is all-or-nothing: with a refusal NOTHING was applied, so "0 conflicts" would not be a count
    note = "" if not rej else " (de geweigerde bestanden apart; de rest is wel geprobeerd)"
    print(f"CONFLICTEN: {len(conf)} bestand(en) met 3-way-conflict, {len(rej)} niet toe te passen{note}")
    for p in conf:
      print(f"  conflict   {p}")
    for p in rej:
      print(f"  geweigerd  {p}")
    if applied.returncode != 0 and not conf and not rej:
      print(applied.stderr.strip())
    print("Niets gecommit; de basis is niet verschoven. Los op in de worktree en draai opnieuw met --keep.")
    return 2

  regen_fail = []
  for path, cmd in GENERATED:
    r = subprocess.run(cmd, cwd=wt, text=True, capture_output=True)
    if r.returncode != 0:
      regen_fail.append((path, " ".join(cmd), (r.stderr or r.stdout).strip().splitlines()[-1:] or [""]))
    else:
      git("add", path, cwd=wt, check=False)
  commit(wt, f"europilot stack on upstream {a.ref}")
  if regen_fail:
    print("OPNIEUW GENEREREN MISLUKT (staan nog op de upstream-versie):")
    for path, cmd, last in regen_fail:
      print(f"  {path}: `{cmd}` -> {last[0]}")
    print("Draai die commando's in een omgeving met de openpilot-afhankelijkheden (de comma), commit, en draai opnieuw.")
    return 3

  if a.skip_tests:
    print("--skip-tests: toegepast en gegenereerd; tests en basisverschuiving overgeslagen.")
    return 4

  env = {**os.environ, "UPSTREAM_BASE_OVERRIDE": target}
  tests = subprocess.run([sys.executable, "-m", "pytest", "europilot", "gateway", "--noconftest", "-q"],
                         cwd=wt, text=True, capture_output=True, env=env)
  meter = subprocess.run([sys.executable, "europilot/tools/upstream_touchpoints.py"],
                         cwd=wt, text=True, capture_output=True, env=env)
  print(f"tests: exit {tests.returncode} -- {(tests.stdout.strip().splitlines() or [''])[-1]}")
  print(f"meter: exit {meter.returncode} -- {meter.stdout.strip() or meter.stderr.strip()}")
  if tests.returncode != 0 or meter.returncode != 0:
    print("ROOD: de basis blijft staan. Herstel in de worktree en draai opnieuw met --keep.")
    return 4

  (wt / BASE_FILE).write_text(target + "\n")
  git("add", BASE_FILE, cwd=wt)
  commit(wt, f"UPSTREAM_BASE -> {a.ref} ({target[:10]})")
  # Land as a merge whose tree IS the sync result, with our branch and the sync branch as
  # parents. A plain PR sync->master would re-conflict on every hunk we resolved here.
  tree = git("rev-parse", f"{branch}^{{tree}}", cwd=wt).stdout.strip()
  sync_head = git("rev-parse", branch, cwd=wt).stdout.strip()
  ident = [] if git("config", "user.email", cwd=wt, check=False).stdout.strip() else \
    ["-c", "user.name=europilot upstream_sync", "-c", "user.email=upstream-sync@europilot.invalid"]
  land = git(*ident, "commit-tree", tree, "-p", ours, "-p", sync_head,
             "-m", f"Merge openpilot {a.ref} into europilot (upstream_sync)").stdout.strip()
  git("branch", "-f", f"land/{safe}", land)
  print(f"GROEN: {BASE_FILE} = {target[:10]} op {branch}.")
  print(f"Landing: land/{safe} = {land[:10]} (boom = sync-resultaat, ouders = {a.ours} + {branch}).")
  print(f"Open een PR van land/{safe} naar {a.ours}; die merget zonder conflicten zolang {a.ours} niet verschoven is.")
  return 0


if __name__ == "__main__":
  sys.exit(main())
