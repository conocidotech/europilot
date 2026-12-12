"""Europilot (EUROPILOT-74): extract the strings that are translated at DISPLAY time.

`potools.extract_strings` only finds literals inside tr()/trn()/tr_noop(). Two
sources of user-visible text never pass through those calls:

* mici widgets: screens hand plain English literals to BigButton, BigToggle,
  dialogs, ...; the widgets call tr() when they draw (see mici/widgets).
* onroad alerts: selfdrived publishes alertText1/2 in English (events.py is
  upstream code we keep untouched); the mici alert renderer calls tr() on them.

This module finds those literals so they land in app.pot. Only constant
strings are extracted; f-strings and computed text (speeds, counters) stay
English at runtime because tr() passes unknown text through unchanged.
"""

import ast
import os

from openpilot.selfdrive.ui.translations.potools import POEntry

# widget class -> (positional indexes, keyword names) that carry display text.
# BigParamControl's 2nd positional is a Params key, so only index 0 there.
WIDGET_TEXT_ARGS: dict[str, tuple[tuple[int, ...], tuple[str, ...]]] = {
  "BigButton": ((0, 1), ("text", "value", "description")),
  "GreyBigButton": ((0, 1), ("text", "value", "description")),
  "SettingsBigButton": ((0, 1), ("text", "value", "description")),
  "BigToggle": ((0, 1), ("text", "value", "description")),
  "BigMultiToggle": ((0,), ("text", "description")),
  "BigMultiParamToggle": ((0,), ("text", "description")),
  "BigParamControl": ((0,), ("text", "description")),
  "BigCircleButton": ((), ("title", "description")),
  "BigCircleToggle": ((), ("title", "description")),
  "BigCircleParamControl": ((), ("title", "description")),
  "BigDialog": ((0, 1), ("title", "description")),
  "SettingDescriptionDialog": ((0, 1), ("title", "description")),
  "BigConfirmationDialog": ((0,), ("title",)),
  "BigConfirmationCircleButton": ((0,), ("title",)),
  "BigInputDialog": ((0,), ("hint",)),
  "Alert": ((0, 1), ("text1", "text2")),
}
# methods on a BigButton that are drawn through tr()
METHOD_TEXT_ARGS = {"set_value"}


def _call_name(node: ast.Call) -> str | None:
  if isinstance(node.func, ast.Name):
    return node.func.id
  if isinstance(node.func, ast.Attribute):
    return node.func.attr
  return None


def _const_str(node: ast.AST) -> str | None:
  if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.strip():
    return node.value
  return None


def _add(seen: dict[str, POEntry], msgid: str, ref: str) -> None:
  if msgid in seen:
    if ref not in seen[msgid].source_refs:
      seen[msgid].source_refs.append(ref)
  else:
    seen[msgid] = POEntry(msgid=msgid, source_refs=[ref])


def _walk(files: list[str], basedir: str, pick) -> list[POEntry]:
  seen: dict[str, POEntry] = {}
  for filepath in files:
    with open(os.path.join(basedir, filepath), encoding="utf-8") as f:
      try:
        tree = ast.parse(f.read(), filename=filepath)
      except SyntaxError:
        continue
    for node in ast.walk(tree):
      if isinstance(node, ast.Call):
        name = _call_name(node)
        if name is not None:
          for arg in pick(name, node):
            s = _const_str(arg)
            if s is not None:
              _add(seen, s, f"{filepath}:{node.lineno}")
  return list(seen.values())


def extract_widget_strings(files: list[str], basedir: str) -> list[POEntry]:
  """Display literals handed to mici widgets that translate when drawn."""
  def pick(name: str, node: ast.Call):
    if name in METHOD_TEXT_ARGS and isinstance(node.func, ast.Attribute):
      return node.args[:1]
    spec = WIDGET_TEXT_ARGS.get(name)
    if spec is None:
      return []
    positions, keywords = spec
    out = [node.args[i] for i in positions if i < len(node.args)]
    out += [k.value for k in node.keywords if k.arg in keywords]
    return out
  return _walk(files, basedir, pick)


def extract_alert_strings(files: list[str], basedir: str) -> list[POEntry]:
  """alert_text_1/2 literals in events.py: arguments 0 and 1 of any *Alert(...)
  constructor and of the *_alert(...) helpers (e.g. soft_disable_alert(text2))."""
  def pick(name: str, node: ast.Call):
    if name.endswith(("Alert", "_alert")):
      return node.args[:2]
    return []
  return _walk(files, basedir, pick)


def merge_entries(base: list[POEntry], extra: list[POEntry]) -> list[POEntry]:
  """Add extra entries to base, combining source refs of duplicate msgids."""
  by_id = {e.msgid: e for e in base}
  out = list(base)
  for e in extra:
    if e.msgid in by_id:
      for ref in e.source_refs:
        if ref not in by_id[e.msgid].source_refs:
          by_id[e.msgid].source_refs.append(ref)
    else:
      by_id[e.msgid] = e
      out.append(e)
  return out
