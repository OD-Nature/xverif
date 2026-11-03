"""Functional gap table boundaries from real VCS/URG AHB reports."""
from __future__ import annotations

import pytest

from xcov.errors import XcovError
from xcov.gap_export import parse_urg_gap_report


# Reduced from the same full64 URG expand_bins report produced for five real
# AHB parameter environments. The static ignore bins follow the uncovered
# cross table without a dashed separator between the two tables.
CAPTURED_CROSS = """Group : ahb_matrix_pkg::ahb_matrix_coverage::cg_data
Summary for Cross size_lane_rw

Samples crossed: cp_size cp_lane cp_rw
CATEGORY                           EXPECTED UNCOVERED COVERED PERCENT MISSING
TOTAL                              14       12        2       14.29   12
Automatically Generated Cross Bins 14       12        2       14.29   12
User Defined Cross Bins            0        0         0

Decompressed uncovered bins for size_lane_rw

cp_size     cp_lane cp_rw COUNT AT LEAST
halfword    lane_0  write 0     1
halfword    lane_0  read  0     1
halfword    lane_2  write 0     1
halfword    lane_2  read  0     1
byte_access lane_0  write 0     1
byte_access lane_0  read  0     1
byte_access lane_1  write 0     1
byte_access lane_1  read  0     1
byte_access lane_2  write 0     1
byte_access lane_2  read  0     1
byte_access lane_3  write 0     1
byte_access lane_3  read  0     1

User Defined Cross Bins for size_lane_rw

Excluded/Illegal bins

NAME           COUNT STATUS
half_unaligned 0     Excluded
word_unaligned 0     Excluded

-------------------------------------------------------------------------------
"""


def test_functional_cross_excluded_bin_table_does_not_become_gaps(tmp_path):
    report = tmp_path / "grpinfo.txt"
    report.write_text(CAPTURED_CROSS)
    rows = parse_urg_gap_report("functional", report)

    assert len(rows) == 12
    assert {row["bin"] for row in rows} == {
        f"[{size}] [lane_{lane}] [{direction}]"
        for size, lanes in (("halfword", (0, 2)), ("byte_access", (0, 1, 2, 3)))
        for lane in lanes
        for direction in ("write", "read")
    }
    assert all(row["cross"] == "size_lane_rw" for row in rows)
    assert all(row["count"] == 0 and row["coverable"] == 1 for row in rows)


@pytest.mark.parametrize("change,expected_count,parsed", [
    (lambda text: text.replace("halfword    lane_0  write 0     1\n", ""), 12, 11),
    (lambda text: text.replace(
        "User Defined Cross Bins            0        0         0",
        "User Defined Cross Bins            1        1         0",
    ), 13, 12),
])
def test_functional_cross_table_boundary_keeps_total_validation(tmp_path, change, expected_count, parsed):
    report = tmp_path / "grpinfo.txt"
    report.write_text(change(CAPTURED_CROSS))
    with pytest.raises(XcovError, match="gap count does not match") as caught:
        parse_urg_gap_report("functional", report)
    assert caught.value.code == "URG_DETAIL_PARSE_INCOMPLETE"
    assert caught.value.detail["expected_count"] == expected_count
    assert caught.value.detail["parsed"] == parsed


@pytest.mark.parametrize("replacement", [
    "Unknown report section\nUser Defined Cross Bins for size_lane_rw",
    "User Defined Cross Bins for another_cross",
])
def test_functional_cross_unknown_trailing_text_fails_closed(tmp_path, replacement):
    report = tmp_path / "grpinfo.txt"
    report.write_text(CAPTURED_CROSS.replace("User Defined Cross Bins for size_lane_rw", replacement))
    with pytest.raises(XcovError, match="compressed or unsupported"):
        parse_urg_gap_report("functional", report)


# Reduced from the RR/FIXED AHB VIP reports: both tables have a second,
# non-gap table immediately after the expanded uncovered rows. The original
# Cross excluded table spans thousands of bins; retain a small representative
# compressed row instead of copying those ranges or the long SHAPE identity.
CAPTURED_VARIABLE = """Group : vip_pkg::monitor::cg
Summary for Variable ahb_all_masters_busreq
CATEGORY          EXPECTED UNCOVERED COVERED PERCENT
User Defined Bins 2        2         0       0.00

Decompressed uncovered bins for ahb_all_masters_busreq
NAME COUNT AT LEAST
master_2_busreq 0 1
master_1_busreq 0 1

User Defined Bins for ahb_all_masters_busreq

Excluded/Illegal bins
NAME COUNT STATUS
ignore_master_3_busreq 0 Excluded
ignore_master_0_busreq 0 Excluded
-------------------------------------------------------------------------------
"""

CAPTURED_AUTO_CROSS = """Group : vip_pkg::monitor::cg
Summary for Cross ahb_cross_all_masters_busreq_grant
Samples crossed: ahb_all_masters_busreq ahb_all_masters_grant
CATEGORY                           EXPECTED UNCOVERED COVERED PERCENT MISSING
Automatically Generated Cross Bins 4        4         0       0.00    4

Decompressed uncovered bins for ahb_cross_all_masters_busreq_grant
ahb_all_masters_busreq ahb_all_masters_grant COUNT AT LEAST
master_2_busreq master_2_grant 0 1
master_2_busreq master_1_grant 0 1
master_1_busreq master_2_grant 0 1
master_1_busreq master_1_grant 0 1

Automatically Generated Cross Bins for ahb_cross_all_masters_busreq_grant

Excluded/Illegal bins
ahb_all_masters_busreq ahb_all_masters_grant COUNT STATUS
[master_127_busreq , master_126_busreq] [master_1_grant] -- Excluded (2 bins)
-------------------------------------------------------------------------------
"""


@pytest.fixture(params=["variable", "auto_cross"])
def trailing_bin_table(request):
    if request.param == "variable":
        return {
            "text": CAPTURED_VARIABLE,
            "object": "ahb_all_masters_busreq",
            "kind": "Variable",
            "footer": "User Defined Bins for ahb_all_masters_busreq",
            "wrong_type_footer": "User Defined Cross Bins for ahb_all_masters_busreq",
            "first_gap": "master_2_busreq 0 1",
            "summary": "User Defined Bins 2        2         0       0.00",
            "larger_summary": "User Defined Bins 3        3         0       0.00",
            "bins": {"master_2_busreq", "master_1_busreq"},
        }
    return {
        "text": CAPTURED_AUTO_CROSS,
        "object": "ahb_cross_all_masters_busreq_grant",
        "kind": "Cross",
        "footer": "Automatically Generated Cross Bins for ahb_cross_all_masters_busreq_grant",
        "wrong_type_footer": "User Defined Bins for ahb_cross_all_masters_busreq_grant",
        "first_gap": "master_2_busreq master_2_grant 0 1",
        "summary": "Automatically Generated Cross Bins 4        4         0       0.00    4",
        "larger_summary": "Automatically Generated Cross Bins 5        5         0       0.00    5",
        "bins": {
            f"[master_{requester}_busreq] [master_{grantee}_grant]"
            for requester in (1, 2) for grantee in (1, 2)
        },
    }


@pytest.mark.parametrize("status", ["Excluded", "Illegal"])
def test_functional_trailing_non_gap_tables_preserve_exact_bins(tmp_path, trailing_bin_table, status):
    fixture = trailing_bin_table
    report = tmp_path / "grpinfo.txt"
    # Illegal is a deliberate variation of the captured Excluded rows.
    report.write_text(fixture["text"].replace(" Excluded", f" {status}"))
    rows = parse_urg_gap_report("functional", report)

    assert len(rows) == len(fixture["bins"])
    assert {row["bin"] for row in rows} == fixture["bins"]
    assert all(row["coverpoint"] == (fixture["object"] if fixture["kind"] == "Variable" else None)
               for row in rows)
    assert all(row["cross"] == (fixture["object"] if fixture["kind"] == "Cross" else None)
               for row in rows)
    assert all(row["covered"] == 0 and row["coverable"] == 1 and row["count"] == 0 for row in rows)


@pytest.mark.parametrize("change", ["missing_row", "larger_summary"])
def test_functional_new_table_boundaries_keep_total_validation(tmp_path, trailing_bin_table, change):
    fixture = trailing_bin_table
    count = len(fixture["bins"])
    if change == "missing_row":
        text = fixture["text"].replace(fixture["first_gap"] + "\n", "")
        expected, parsed = count, count - 1
    else:
        text = fixture["text"].replace(fixture["summary"], fixture["larger_summary"])
        expected, parsed = count + 1, count
    report = tmp_path / "grpinfo.txt"
    report.write_text(text)
    with pytest.raises(XcovError, match="gap count does not match") as caught:
        parse_urg_gap_report("functional", report)
    assert caught.value.code == "URG_DETAIL_PARSE_INCOMPLETE"
    assert caught.value.detail == {
        "metric": "functional", "object": fixture["object"],
        "expected_count": expected, "parsed": parsed,
    }


@pytest.mark.parametrize("change", ["wrong_object", "wrong_type", "unknown_line"])
def test_functional_new_table_boundaries_reject_unrecognized_text(tmp_path, trailing_bin_table, change):
    fixture = trailing_bin_table
    footer = fixture["footer"]
    replacement = {
        "wrong_object": footer.replace(fixture["object"], "another_object"),
        "wrong_type": fixture["wrong_type_footer"],
        "unknown_line": "Unknown report section\n" + footer,
    }[change]
    report = tmp_path / "grpinfo.txt"
    report.write_text(fixture["text"].replace(footer, replacement))
    with pytest.raises(XcovError, match="compressed or unsupported") as caught:
        parse_urg_gap_report("functional", report)
    assert caught.value.code == "URG_DETAIL_PARSE_INCOMPLETE"
    assert caught.value.detail["object"] == fixture["object"]


@pytest.mark.parametrize("bad_numbers", ["bad 1", "0 bad"])
def test_functional_trailing_tables_do_not_hide_bad_gap_numbers(tmp_path, trailing_bin_table, bad_numbers):
    fixture = trailing_bin_table
    report = tmp_path / "grpinfo.txt"
    invalid_row = fixture["first_gap"].removesuffix("0 1") + bad_numbers
    report.write_text(fixture["text"].replace(fixture["first_gap"], invalid_row))
    with pytest.raises(XcovError, match="compressed or unsupported") as caught:
        parse_urg_gap_report("functional", report)
    assert caught.value.code == "URG_DETAIL_PARSE_INCOMPLETE"


def test_functional_trailing_tables_do_not_hide_compressed_gap_rows(tmp_path, trailing_bin_table):
    fixture = trailing_bin_table
    report = tmp_path / "grpinfo.txt"
    text = fixture["text"].replace("COUNT AT LEAST\n", "COUNT AT LEAST NUMBER\n")
    text = text.replace(fixture["first_gap"], fixture["first_gap"] + " 2")
    report.write_text(text)
    with pytest.raises(XcovError, match="bin row is not expanded") as caught:
        parse_urg_gap_report("functional", report)
    assert caught.value.code == "URG_DETAIL_PARSE_INCOMPLETE"


def test_functional_trailing_tables_continue_with_later_variables_and_crosses(tmp_path):
    report = tmp_path / "grpinfo.txt"
    report.write_text(CAPTURED_VARIABLE + CAPTURED_AUTO_CROSS.split("\n", 1)[1] + """
Summary for Variable later_point
User Defined Bins 1 1 0 0.00
Uncovered bins
NAME COUNT AT LEAST
later_bin 0 1
-------------------------------------------------------------------------------
""")
    rows = parse_urg_gap_report("functional", report)
    assert len(rows) == 7
    assert [row["coverpoint"] or row["cross"] for row in rows] == [
        "ahb_all_masters_busreq", "ahb_all_masters_busreq",
        *(["ahb_cross_all_masters_busreq_grant"] * 4), "later_point",
    ]
    assert rows[-1]["bin"] == "later_bin"


def test_functional_trailing_tables_keep_type_and_distinct_instance_scopes(tmp_path):
    report = tmp_path / "grpinfo.txt"
    body = CAPTURED_VARIABLE.split("\n", 1)[1]
    report.write_text(CAPTURED_VARIABLE + "".join(
        f"Group Instance : uvm_test_top.{instance}.coverage\nGroup:\nvip_pkg::monitor::cg\n{body}"
        for instance in ("env0", "env1")
    ))
    rows = parse_urg_gap_report("functional", report)
    assert len(rows) == 6
    assert {(row["scope"], row["bin"]) for row in rows} == {
        (scope, bin_name)
        for scope in ("vip_pkg.monitor", "uvm_test_top.env0", "uvm_test_top.env1")
        for bin_name in ("master_1_busreq", "master_2_busreq")
    }
    assert {row["covergroup"] for row in rows} == {"vip_pkg::monitor::cg"}
    assert len({row["full_name"] for row in rows}) == 6
