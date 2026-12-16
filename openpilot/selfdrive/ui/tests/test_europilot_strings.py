"""EUROPILOT-74: the display-time string extractor for mici widgets and alerts."""

from openpilot.selfdrive.ui.translations.europilot_strings import (
  extract_alert_strings, extract_widget_strings, merge_entries,
)
from openpilot.selfdrive.ui.translations.potools import POEntry

WIDGETS = '''
a = BigParamControl("enable SSH", "SshEnabled", description="Access the device remotely.")
b = BigButton("regulatory info", "", icon)
c = BigToggle(f"speed {v}", "on")
d = GreyBigButton("", "scroll for details")
e = BigInputDialog("enter APN...", default_text="")
btn.set_value("not connected")
label.set_text("not translated by the widget")
f = Alert(text1="TAKE CONTROL IMMEDIATELY", text2="System Unresponsive")
'''

EVENTS = '''
X = {
  1: {ET.PERMANENT: Alert("Pay Attention", "Driver Distracted", AlertStatus.normal)},
  2: {ET.SOFT_DISABLE: soft_disable_alert("Low Memory: Reboot Your Device")},
  3: {ET.NO_ENTRY: NoEntryAlert("Slow down to engage")},
  4: {ET.WARNING: Alert(f"{speed} km/h", "", AlertStatus.normal)},
}
cloudlog.error("not an alert")
'''


def _ids(entries):
  return {e.msgid for e in entries}


def _write(tmp_path, name, src):
  (tmp_path / name).write_text(src, encoding="utf-8")
  return [name]


def test_widget_literals_extracted_but_not_param_keys(tmp_path):
  ids = _ids(extract_widget_strings(_write(tmp_path, "w.py", WIDGETS), str(tmp_path)))
  assert {"enable SSH", "Access the device remotely.", "regulatory info", "scroll for details",
          "enter APN...", "not connected", "TAKE CONTROL IMMEDIATELY", "System Unresponsive"} <= ids
  assert "SshEnabled" not in ids                      # BigParamControl's param key
  assert "" not in ids                                # empty strings are skipped
  assert "not translated by the widget" not in ids    # UnifiedLabel.set_text is not translated
  assert not any("speed" in i for i in ids)           # f-strings stay English


def test_alert_texts_extracted_from_events(tmp_path):
  ids = _ids(extract_alert_strings(_write(tmp_path, "events.py", EVENTS), str(tmp_path)))
  assert {"Pay Attention", "Driver Distracted", "Low Memory: Reboot Your Device", "Slow down to engage"} == ids


def test_merge_keeps_one_entry_per_msgid():
  base = [POEntry(msgid="edit", source_refs=["a.py"])]
  merged = merge_entries(base, [POEntry(msgid="edit", source_refs=["b.py"]), POEntry(msgid="new", source_refs=["c.py"])])
  assert [e.msgid for e in merged] == ["edit", "new"]
  assert merged[0].source_refs == ["a.py", "b.py"]
