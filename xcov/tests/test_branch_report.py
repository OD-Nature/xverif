"""Explicit URG branch IDs and adjacent decision tables."""
import pytest

from xcov.code_export import CoverageExportParseError, _branch_groups


REPORT = """1 assign first = x ? a : b;
                 -1-
Branches:
-1-       Status
1         Unreachable
0         Covered

2 assign second = enable ? a :
3                 (sel ? b : c);

ID         LINE
-1-        2        enable

Branches:
-1-       Status
1         Covered
0         Not Covered

4 if (valid)
  -1-
Branches:
-1-       Status
1         Not Covered
0         Unreachable
0         Excluded
0         Illegal
X         Not Covered
"""


def test_explicit_source_table_and_mixed_statuses(tmp_path):
    source = tmp_path / "dut.sv"
    source.write_text("\nassign second = enable ? a :\n(sel ? b : c);\n")
    groups = _branch_groups(REPORT, ["dut.sv"], [str(source)])
    assert len(groups) == 2
    term = groups[0]["decision_path"][0]
    assert term["expression"] == "enable"
    assert term["at"] == "dut.sv:2"
    assert [row["values"] for row in groups[1]["uncovered"]] == [["1"], ["X"]]


@pytest.mark.parametrize("mapping", ["-1- 20 enable", "-1- 2 unrelated"])
def test_wrong_location_or_predicate_fails_closed(mapping):
    report = REPORT.replace("-1-        2        enable", mapping)
    with pytest.raises(CoverageExportParseError, match="ID/LINE predicate"):
        _branch_groups(report, ["dut.sv"], [])


@pytest.mark.parametrize("statement, predicate", [
    ("q <= sel ? a : b;", "sel"),
    ("assign q = lhs <= rhs ? a : b;", "lhs <= rhs"),
])
def test_adjacent_tables_keep_first_numbered_line(tmp_path, statement, predicate):
    source = tmp_path / "dut.sv"
    source.write_text("if (ready) x = y;\n" + statement + "\n")
    report = f"""1 if (ready) x = y;
  -1-
Branches:
-1- Status
1   Covered
2 {statement}
ID LINE
-1- 2 {predicate}
Branches:
-1- Status
0   Not Covered
"""
    groups = _branch_groups(report, ["dut.sv"], [str(source)])
    assert groups[0]["decision_path"][0]["expression"] == predicate


def test_missing_status_header_cannot_borrow_next_table():
    report = REPORT.replace("-1-       Status", "", 1)
    with pytest.raises(CoverageExportParseError, match="status header is missing"):
        _branch_groups(report, ["dut.sv"], [])
