"""EUROPILOT-10: the touchpoint list parser (the git measurement runs in its own workflow)."""

from europilot.tools.upstream_touchpoints import LIST_FILE, listed_files


def test_only_table_rows_with_a_backticked_path_count():
  text = "| File | Reason |\n|---|---|\n| `a/b.py` | why |\n| not a path | x |\nsee `c.py` here\n"
  assert listed_files(text) == {"a/b.py"}


def test_real_list_is_not_empty_and_has_the_hook_files():
  listed = listed_files(LIST_FILE.read_text())
  assert {"openpilot/system/manager/process_config.py", "openpilot/cereal/services.py"} <= listed
