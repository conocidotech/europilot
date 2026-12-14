"""EUROPILOT-10 criterion 5: only customReservedN renames in log.capnp."""

from europilot.tools.capnp_reserved_check import violations

UP_LOG = """struct Event {
  # DO change the name of the field and struct
  customReserved0 @107 :Custom.CustomReserved0;
  customReserved1 @108 :Custom.CustomReserved1;
  carState @22 :Car.CarState;
}
"""
UP_CUSTOM = """struct CustomReserved0 @0x81c2f05a394cf4af {
}
struct CustomReserved1 @0xaedffd8f31e7b55d {
}
"""
OUR_CUSTOM = """struct NdwMatrixSigns @0x81c2f05a394cf4af {
  valid @0 :Bool;
}
struct CustomReserved1 @0xaedffd8f31e7b55d {
}
struct Extra @0x1234567890abcdef {
}
"""


def ours(**repl):
    s = UP_LOG
    for a, b in repl.items():
        s = s.replace(a, b)
    return s


def check(log, custom=OUR_CUSTOM):
    return violations(UP_LOG, log, UP_CUSTOM, custom)


def test_unchanged_is_clean():
    assert check(UP_LOG, UP_CUSTOM) == []


def test_sanctioned_rename_is_clean():
    log = UP_LOG.replace("customReserved0 @107 :Custom.CustomReserved0;", "euNdwMatrixSigns @107 :Custom.NdwMatrixSigns;")
    assert check(log) == []


def test_comment_edit_is_not_a_violation():
    assert check(UP_LOG.replace("# DO change", "# europilot: DO change")) == []


def test_changed_id_is_a_violation():
    log = UP_LOG.replace("customReserved0 @107 :Custom.CustomReserved0;", "euNdwMatrixSigns @150 :Custom.NdwMatrixSigns;")
    assert check(log)


def test_pointing_to_another_struct_is_a_violation():
    log = UP_LOG.replace("customReserved0 @107 :Custom.CustomReserved0;", "euExtra @107 :Custom.Extra;")
    assert any("not to the struct of CustomReserved0" in v for v in check(log))


def test_new_field_is_a_violation():
    log = UP_LOG.replace("  carState @22", "  euNew @200 :Custom.Extra;\n  carState @22")
    assert any("@200" in v for v in check(log))


def test_editing_an_upstream_field_is_a_violation():
    assert check(UP_LOG.replace("carState @22 :Car.CarState;", "carState @22 :Car.CarStateX;"))


def test_dropping_a_reserved_field_is_a_violation():
    assert any("removed without a rename" in v for v in check(UP_LOG.replace("  customReserved1 @108 :Custom.CustomReserved1;\n", "")))
