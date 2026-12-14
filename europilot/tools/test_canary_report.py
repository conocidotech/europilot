"""EUROPILOT-77: canary job summary from upstream_sync output."""

from europilot.tools.canary_report import report

REJECTED = """basis 6939d172e8 -> upstream x
CONFLICTEN: 0 bestand(en) met 3-way-conflict, 1 niet toe te passen
  geweigerd  openpilot/selfdrive/ui/mici/layouts/settings/toggles.py
Niets gecommit; de basis is niet verschoven.
"""
CONFLICT = """CONFLICTEN: 2 bestand(en) met 3-way-conflict, 0 niet toe te passen
  conflict   openpilot/cereal/log.capnp
  conflict   openpilot/selfdrive/foo.py
"""
TP = {"openpilot/selfdrive/ui/mici/layouts/settings/toggles.py", "openpilot/cereal/log.capnp"}


def test_clean_apply_passes():
    for code in (3, 4):
        assert report("...", code, "abc", TP)[0] == 0


def test_rejected_file_fails_and_is_named():
    code, md = report(REJECTED, 2, "4f3eb3f8fe", TP)
    assert code == 2 and "toggles.py" in md and "patch rejected" in md and "NOTHING was applied" in md


def test_unlisted_conflict_is_flagged():
    code, md = report(CONFLICT, 2, "abc", TP)
    assert code == 2
    assert "| `openpilot/cereal/log.capnp` | 3-way conflict | yes |" in md
    assert "`openpilot/selfdrive/foo.py` | 3-way conflict | **NO" in md


def test_not_measured_is_never_clean():
    assert report("fatal: bad ref", 1, "abc", TP)[0] == 1
    assert report("garbage", 2, "abc", TP)[0] == 1   # exit 2 but no parsable file list
    assert report("", 0, "abc", TP)[0] == 1          # exit 0 means the base moved: not a canary run


def test_renamed_touchpoint_is_recognised():
    d = "openpilot/selfdrive/ui/mici/layouts/settings/"
    log = f"  hernoemd door upstream, gevolgd: {d}toggles.py -> {d}driving.py\n" + f"  conflict   {d}driving.py\n"
    code, md = report(log, 2, "abc", TP)
    assert code == 2 and "yes, as `openpilot/selfdrive/ui/mici/layouts/settings/toggles.py` (renamed upstream)" in md
