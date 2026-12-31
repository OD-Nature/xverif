"""URG exclusion suffixes are annotations, not hierarchy names."""
import pytest

from xcov.code_export import (
    CoverageExportParseError,
    _module_has_only_target,
    _module_name,
    _section,
    parse_metric_report,
)


def test_exact_instance_with_exclusion_annotation():
    for suffix in ['', '(x)', '(X)']:
        text = f'''Module : dut
Module self-instances :
SCORE LINE NAME
100 100 top.dut{suffix}
------------
Line Coverage for Instance : top.dut{suffix}
TOTAL 2 2 100.00
============
'''
        assert _module_name(text, 'top.dut') == 'dut'
        assert _module_has_only_target(text, 'dut', 'top.dut')
        assert 'TOTAL 2 2' in _section(text, 'line', 'top.dut', 'dut')
        with pytest.raises(CoverageExportParseError):
            _section(text, 'line', 'top.du', 'unknown')


def test_parent_and_subtree_references_do_not_claim_an_instance():
    report = """Module : child
Module self-instances :
SCORE LINE NAME
10.53 10.53 top.u_child
------------
Module Instance : top.u_child
Parent :
SCORE LINE NAME
100.00 100.00 top
Subtrees :
SCORE LINE NAME
-- -- top.u_child.u_leaf
============
Module : actual_top
Module self-instances :
SCORE LINE NAME
100.00 100.00 top
------------
Line Coverage for Module : actual_top
TOTAL 28 28 100.00
"""
    assert _module_name(report, 'top.u_child') == 'child'
    assert _module_name(report, 'top.u_child.u_leaf') == 'unknown'
    assert _module_name(report, 'top') == 'actual_top'
    assert 'TOTAL 28 28' in _section(report, 'line', 'top', 'actual_top')


def test_interface_line_gap_uses_svi_source():
    text = """Module : bus_if
Source File(s) :
/fixture/bus_if.svi
Module self-instances :
SCORE LINE NAME
50.00 50.00 top.bus
------------
Line Coverage for Module : bus_if
TOTAL 2 1 50.00
INITIAL 12 2 1 50.00
12 1/2 ==> init();
============
"""
    report = parse_metric_report(text, 'top.bus', 'line')
    assert report['source_files'] == ['bus_if.svi']
    assert report['gap_count'] == 1
    with pytest.raises(CoverageExportParseError, match='source file is missing'):
        parse_metric_report(text.replace('/fixture/bus_if.svi', ''), 'top.bus', 'line')


def test_unknown_annotation_not_silently_accepted():
    with pytest.raises(CoverageExportParseError):
        _section('Line Coverage for Instance : top.dut(other)\n', 'line', 'top.dut', 'unknown')


def test_missing_instance_table_cannot_borrow_sibling_status():
    report = """Module Instance : top.a(x)
Module Instance : top.b
Instance :

SCORE LINE
50.00 --
"""
    assert _section(report, "line", "top.b", "unknown") == ""
    with pytest.raises(CoverageExportParseError, match="target instance detail"):
        _section(report, "line", "top.a", "unknown")


def test_indented_parent_table_ends_self_instances_without_separator():
    report = """Module : leaf
Module self-instances :
SCORE LINE NAME
100 100 top.leaf(x)
  Parent :
100 100 top
"""
    assert _module_has_only_target(report, "leaf", "top.leaf")
    assert _module_name(report, "top") == "unknown"
