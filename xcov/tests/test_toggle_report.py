"""URG packed-array remainder rows and exact missing-edge accounting."""
import pytest

from xcov import code_export
from xcov.code_export import CoverageExportParseError, _toggle_bits, _toggle_gaps, parse_metric_report
from xcov.errors import XcovError


def test_remainder_excludes_all_explicit_rows():
    rows = """Port Details
data[0][7:0] Yes Yes Yes OUTPUT
data[1][2:0] Yes Yes Yes OUTPUT
Other bits of data[3:0][7:0] No No No OUTPUT
"""
    gaps = _toggle_gaps(rows)
    expected = {f"data[{i}][{j}]" for i in range(1, 4) for j in range(8)
                if i != 1 or j > 2}
    assert {g["object"] for g in gaps} == expected
    assert len(gaps) == 21
    assert all(g["missing_edges"] == ["1->0", "0->1"] for g in gaps)


def test_other_bits_and_an_explicit_gap_account_for_all_edges_in_v2():
    report = """Toggle Coverage for Instance : top
Total Bits 66 23 34.85
Port Details
data[0][7:0] Yes Yes Yes OUTPUT
data[1][2:0] Yes Yes Yes OUTPUT
Other bits of data[3:0][7:0] No No No OUTPUT
valid No Yes No OUTPUT
"""
    result = parse_metric_report(report, "top", "toggle")
    assert result["schema"] == "xcov.code_coverage.toggle.v2"
    assert result["gap_count"] == 22
    assert sum(len(g["missing_edges"]) for g in result["gaps"]) == result["coverage"]["missing"] == 43
    assert all("required" not in g for g in result["gaps"])
    assert code_export.render_metric_xout(result, "report.txt").startswith("@xcov.code_coverage.toggle.v2\n")
    partial = report.replace("Other bits of data[3:0][7:0] No No No OUTPUT\n", "")
    with pytest.raises(CoverageExportParseError, match="toggle edge count"):
        parse_metric_report(partial, "top", "toggle")


def test_single_edge_and_unreachable_context():
    rows = """Signal Details
data[0:1] Unreachable Unreachable Unreachable
Other bits of data[0:3] No No Yes
"""
    assert [(g["object"], g["missing_edges"]) for g in _toggle_gaps(rows)] == [
        ("data[2]", ["1->0"]), ("data[3]", ["1->0"]),
    ]


def test_missing_context_fails_closed():
    with pytest.raises(CoverageExportParseError, match="disjoint context"):
        _toggle_gaps("Port Details\nOther bits of data[3:0] No No No OUTPUT")


def test_overlapping_explicit_rows_are_not_double_counted():
    with pytest.raises(CoverageExportParseError, match="overlap"):
        _toggle_gaps("Signal Details\nbus[1:0] No No Yes\nbus[2:1] No No Yes")


def test_remainder_checks_row_budget_before_creating_gap_objects(monkeypatch):
    monkeypatch.setattr(code_export, "MAX_GAP_ROWS", 2)
    with pytest.raises(XcovError) as error:
        _toggle_gaps("Signal Details\nbus[0] Yes Yes Yes\nOther bits of bus[3:0] No No Yes")
    assert error.value.code == "RESOURCE_BUDGET_EXCEEDED"


def test_toggle_summary_counts_edges_across_dimensions():
    report = """Toggle Coverage for Instance : top
Total Bits 8 4 50.00
Signal Details
bus[1:0][-1:0] No Yes No
"""
    result = parse_metric_report(report, "top", "toggle")
    assert result["gap_count"] == 1
    assert result["coverage"]["missing"] == 4
    assert _toggle_bits("bus[0][-1:0]") == {"bus[0][-1]", "bus[0][0]"}
    with pytest.raises(CoverageExportParseError, match="toggle edge count"):
        parse_metric_report(report.replace("8 4", "8 3"), "top", "toggle")


def test_single_wide_range_is_not_materialized():
    gaps = _toggle_gaps("Signal Details\nbus[2000000:0] No Yes No")
    assert [gap["object"] for gap in gaps] == ["bus[2000000:0]"]


def test_toggle_exclusion_requires_complete_multidimensional_edges():
    from xcov.backend import _toggle_gap_records

    gap = {"gap_id": "T1", "object": "bus[1:0][-1:0]", "missing_edges": ["0->1"]}
    records = [
        {"ancestors": [{"type": "npiCovSignal", "name": "bus"},
                       {"type": "npiCovSignalBit", "name": f"bus[{i}][{j}]"}],
         "name": "0 -> 1"}
        for i in range(2) for j in (-1, 0)
    ]
    assert _toggle_gap_records(gap, records) == records
    with pytest.raises(XcovError, match="incomplete"):
        _toggle_gap_records(gap, records[:-1])
    with pytest.raises(XcovError, match="multiple"):
        _toggle_gap_records(gap, [*records, records[0]])
    with pytest.raises(XcovError, match="incomplete"):
        _toggle_gap_records(dict(gap, object="bus[2000000000:0]"), records)
