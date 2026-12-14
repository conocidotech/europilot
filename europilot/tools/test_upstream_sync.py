"""EUROPILOT-76: upstream_sync.py against a small synthetic repo.

Layout per test: `up` = upstream history (base -> release), `master` = base + our stack.
The script and the touchpoint meter are copied in, so ROOT points at the synthetic repo.
"""
import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def sh(cwd, *args):
  return subprocess.run(args, cwd=cwd, check=True, text=True, capture_output=True).stdout.strip()


def commit(repo, msg):
  sh(repo, "git", "add", "-A")
  sh(repo, "git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", msg)
  return sh(repo, "git", "rev-parse", "HEAD")


def write(repo, path, text):
  p = repo / path
  p.parent.mkdir(parents=True, exist_ok=True)
  p.write_text(text)


@pytest.fixture
def repo(tmp_path):
  r = tmp_path / "ep"
  r.mkdir()
  sh(r, "git", "init", "-q", "-b", "master")
  write(r, "openpilot/planner.py", "a = 1\nb = 2\nc = 3\n")
  write(r, "openpilot/other.py", "x = 1\n")
  write(r, ".github/workflows/up.yaml", "on: push\n")
  write(r, "uv.lock", "lock-v1\n")
  write(r, "europilot/UPSTREAM_TOUCHPOINTS.md", "| `openpilot/planner.py` | hook | — | keep |\n| `uv.lock` | generated | — | regenerate |\n")
  write(r, "europilot/__init__.py", "")
  write(r, "gateway/__init__.py", "")
  base = commit(r, "upstream base")
  sh(r, "git", "branch", "up")
  # our stack on master
  write(r, "openpilot/planner.py", "a = 1\nb = 2  # europilot hook\nc = 3\n")
  (r / ".github/workflows/up.yaml").unlink()
  write(r, "europilot/UPSTREAM_BASE", base + "\n")
  write(r, "europilot/test_ok.py", "def test_ok():\n  assert True\n")
  tools = r / "europilot/tools"
  tools.mkdir()
  for f in ("upstream_sync.py", "upstream_touchpoints.py", "__init__.py"):
    shutil.copy(HERE / f, tools / f)
  commit(r, "europilot stack")
  return r


def run_sync(repo, ref, tmp_path):
  spec = importlib.util.spec_from_file_location("us", repo / "europilot/tools/upstream_sync.py")
  mod = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(mod)
  mod.GENERATED = [("uv.lock", ["sh", "-c", "echo regenerated > uv.lock"])]
  return mod.main([ref, f"--worktree={tmp_path / 'wt'}"]), tmp_path / "wt"


def upstream_release(repo, planner, extra=None):
  sh(repo, "git", "checkout", "-q", "up")
  write(repo, "openpilot/planner.py", planner)
  write(repo, ".github/workflows/up.yaml", "on: [push, pull_request]\n")
  write(repo, "uv.lock", "lock-v2-upstream\n")
  for path, text in (extra or {}).items():
    write(repo, path, text)
  sha = commit(repo, "upstream release")
  sh(repo, "git", "tag", "v9")
  sh(repo, "git", "checkout", "-q", "master")
  return sha


def test_clean_sync_moves_base_and_lands_without_touching_master(repo, tmp_path):
  master_before = sh(repo, "git", "rev-parse", "master")
  rel = upstream_release(repo, "a = 1\nb = 2\nc = 3\nd = 4\n", {"openpilot/other.py": "x = 2\n"})
  code, wt = run_sync(repo, "v9", tmp_path)
  assert code == 0
  assert sh(repo, "git", "rev-parse", "master") == master_before            # master untouched
  assert (wt / "europilot/UPSTREAM_BASE").read_text().strip() == rel        # base moved
  assert (wt / "openpilot/planner.py").read_text() == "a = 1\nb = 2  # europilot hook\nc = 3\nd = 4\n"
  assert (wt / "openpilot/other.py").read_text() == "x = 2\n"               # upstream change kept
  assert not (wt / ".github/workflows/up.yaml").exists()                    # our delete wins
  assert (wt / "uv.lock").read_text() == "regenerated\n"                    # regenerated, not merged
  land = sh(repo, "git", "rev-parse", "land/v9")
  assert sh(repo, "git", "rev-parse", f"{land}^{{tree}}") == sh(repo, "git", "rev-parse", "sync/v9^{tree}")
  assert sh(repo, "git", "rev-parse", f"{land}^1") == master_before


def test_conflict_reports_file_and_moves_nothing(repo, tmp_path, capsys):
  base = (repo / "europilot/UPSTREAM_BASE").read_text().strip()
  upstream_release(repo, "a = 1\nb = 20\nc = 3\n")                          # same line as our hook
  code, wt = run_sync(repo, "v9", tmp_path)
  assert code == 2
  assert "conflict   openpilot/planner.py" in capsys.readouterr().out
  assert (wt / "europilot/UPSTREAM_BASE").read_text().strip() == base
  assert sh(repo, "git", "branch", "--list", "land/v9") == ""


def test_red_tests_keep_the_base(repo, tmp_path):
  base = (repo / "europilot/UPSTREAM_BASE").read_text().strip()
  write(repo, "europilot/test_ok.py", "def test_ok():\n  assert False\n")
  commit(repo, "a red test on our side")
  upstream_release(repo, "a = 1\nb = 2\nc = 3\nd = 4\n")
  code, wt = run_sync(repo, "v9", tmp_path)
  assert code == 4
  assert (wt / "europilot/UPSTREAM_BASE").read_text().strip() == base


def test_unknown_ref_is_not_measured(repo, tmp_path):
  code, _ = run_sync(repo, "v-does-not-exist", tmp_path)
  assert code == 1



def upstream_change(repo, fn):
  """One upstream release commit built by fn(repo) on the `up` branch, tagged v9."""
  sh(repo, "git", "checkout", "-q", "up")
  fn(repo)
  sha = commit(repo, "upstream release")
  sh(repo, "git", "tag", "v9")
  sh(repo, "git", "checkout", "-q", "master")
  return sha


def test_follows_an_upstream_rename(repo, tmp_path, capsys):
  # upstream renamed toggles.py -> driving.py on master (#39338); our hunk must follow
  def rename(r):
    sh(r, "git", "mv", "openpilot/planner.py", "openpilot/planning.py")
    write(r, "openpilot/planning.py", "a = 1\nb = 2\nc = 3\nd = 4\n")
  upstream_change(repo, rename)
  write(repo, "europilot/UPSTREAM_TOUCHPOINTS.md",
        "| `openpilot/planning.py` | hook | — | keep |\n| `uv.lock` | generated | — | regenerate |\n")
  commit(repo, "touchpoint follows the rename")
  code, wt = run_sync(repo, "v9", tmp_path)
  out = capsys.readouterr().out
  assert "gevolgd: openpilot/planner.py -> openpilot/planning.py" in out
  assert (wt / "openpilot/planning.py").read_text() == "a = 1\nb = 2  # europilot hook\nc = 3\nd = 4\n"
  assert not (wt / "openpilot/planner.py").exists()
  assert code == 0, out


def test_a_refused_file_does_not_hide_the_other_conflicts(repo, tmp_path, capsys):
  write(repo, "openpilot/other.py", "x = 1  # europilot\n")
  commit(repo, "we touch other.py too")
  def change(r):
    sh(r, "git", "rm", "-q", "openpilot/other.py")       # our hunk there is refused
    write(r, "openpilot/planner.py", "a = 1\nb = 20\nc = 3\n")   # and a real conflict
  upstream_change(repo, change)
  code, _ = run_sync(repo, "v9", tmp_path)
  out = capsys.readouterr().out
  assert code == 2
  assert "geweigerd  openpilot/other.py" in out
  assert "conflict   openpilot/planner.py" in out        # used to be hidden behind the refusal
