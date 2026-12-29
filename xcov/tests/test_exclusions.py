"""CSV and session checks with no NPI, license or VDB dependency."""
from __future__ import annotations

import pytest

from xcov.errors import XcovError
from xcov.exclusions_csv import format_directory, format_document, parse_directory, parse_document


def test_csv_parser_preserves_standard_csv_quoting_and_source_groups(
    tmp_path, write_exclusion_csvs,
):
    root = tmp_path / "coverage_exclusions"
    write_exclusion_csvs(root, code_reason='不可达,"恢复"路径')
    documents = parse_directory(root)
    code = documents[0]
    assert code.groups[0].rows[0]["reason"] == '不可达,"恢复"路径'
    assert parse_document(root / "functional_exclusions.csv", "functional").row_count == 1


def test_csv_multiline_quote_scan_is_linear(monkeypatch):
    from xcov import exclusions_csv

    physical_lines = 10_000
    text = 'scope,metric,line,object,bin,reason\n"' + (
        "reason line\n" * physical_lines
    ) + 'end"\n'
    scanned = 0
    original = exclusions_csv._advance_quote_state

    def counted(chunk, quoted):
        nonlocal scanned
        scanned += len(chunk)
        return original(chunk, quoted)

    monkeypatch.setattr(exclusions_csv, "_advance_quote_state", counted)
    entries = exclusions_csv._logical_entries(text)
    assert len(entries) == 2
    assert scanned <= len(text)


def test_csv_field_budget_fails_before_resolution(tmp_path, monkeypatch, write_exclusion_csvs):
    from xcov import exclusions_csv

    monkeypatch.setattr(exclusions_csv, "MAX_CSV_FIELD_CHARS", 8)
    root = tmp_path / "coverage_exclusions"
    write_exclusion_csvs(root)
    code = root / "code_exclusions.csv"
    code.write_text(
        code.read_text(encoding="utf-8").replace(
            "不可达,恢复路径", "reason-is-too-long",
        ),
        encoding="utf-8",
    )
    with pytest.raises(XcovError) as caught:
        parse_document(code, "code")
    assert caught.value.code == "RESOURCE_BUDGET_EXCEEDED"
    assert caught.value.detail["resource_kind"] == "csv_field_chars"


def test_csv_parser_rejects_noncontiguous_group_and_unknown_column(tmp_path):
    path = tmp_path / "code_exclusions.csv"
    path.write_text(
        "# schema_version=xcov-code-exclusions.v1\n"
        "# coverage_kind=code\n"
        "scope,metric,line,object,bin,reason\n"
        "# source_file=a.sv\n"
        "top,line,1,,,one\n"
        "# source_file=b.sv\n"
        "top,line,2,,,two\n"
        "# source_file=a.sv\n"
        "top,line,3,,,three\n",
        encoding="utf-8",
    )
    with pytest.raises(XcovError, match="not contiguous"):
        parse_document(path, "code")

    path.write_text(
        "# schema_version=xcov-code-exclusions.v1\n"
        "# coverage_kind=code\n"
        "scope,metric,line,object,bin,reason,unknown\n",
        encoding="utf-8",
    )
    with pytest.raises(XcovError, match="header must be exactly"):
        parse_document(path, "code")


def test_session_close_rejects_unsaved_reasons_and_requires_explicit_discard():
    from xcov.session import XcovSession

    class Backend:
        def close(self):
            pass

    session = XcovSession("isolated", "/unused.vdb", Backend(), None)
    session.record_exclusion("row", {"reason": "未持久化原因", "csv_row": {}})
    assert session.exclusion_records
    with pytest.raises(XcovError) as caught:
        session.close()
    assert caught.value.code == "UNPERSISTED_EXCLUSION_REASON"
    assert session.exclusion_records

    discarded = session.close(confirm_discard_reasons=True)
    assert discarded == 1
    assert session.exclusion_records == {}


def test_formatter_is_stable_and_check_does_not_write(tmp_path, write_exclusion_csvs):
    root = tmp_path / "coverage_exclusions"
    write_exclusion_csvs(root)
    document = parse_directory(root)[0]
    first = format_document(document)
    formatted_path = root / "code_exclusions.csv"
    formatted_path.write_text(first, encoding="utf-8")
    assert format_document(parse_directory(root)[0]) == first


def test_container_csv_is_optional_and_validates_exact_target_shapes(
    tmp_path, write_exclusion_csvs,
):
    root = tmp_path / "coverage_exclusions"
    write_exclusion_csvs(root)
    assert parse_directory(root)[-1].groups == []
    path = root / "container_exclusions.csv"
    path.write_text(
        "# schema_version=xcov-container-exclusions.v1\n"
        "# coverage_kind=container\n"
        "target_kind,scope,covergroup,item,expansion_root,reason\n"
        "instance,top.u_dut,,,top,递归展开目标\n"
        "covergroup,top,top::behavior_cg,,,排除整个组\n"
        "coverpoint,top,top::behavior_cg,sel_cp,,排除整个点\n"
        "cross,top,top::behavior_cg,sel_cross,,排除整个交叉\n",
        encoding="utf-8",
    )
    document = parse_directory(root)[-1]
    assert document.row_count == 4
    assert "# source_file=" not in format_document(document)

    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "covergroup,top,top::behavior_cg,,,排除整个组",
            "covergroup,top,top::behavior_cg,sel_cp,,排除整个组",
        ),
        encoding="utf-8",
    )
    with pytest.raises(XcovError, match="empty item"):
        parse_directory(root)


def test_format_directory_check_write_and_idempotent(tmp_path, write_exclusion_csvs):
    root = tmp_path / "coverage_exclusions"
    write_exclusion_csvs(root)
    before = {
        path.name: path.read_bytes()
        for path in root.glob("*.csv")
    }
    checked = format_directory(str(root), write=False)
    assert {item["status"] for item in checked} <= {"needs_format", "current"}
    assert {
        path.name: path.read_bytes()
        for path in root.glob("*.csv")
    } == before

    written = format_directory(str(root), write=True)
    assert any(item["status"] == "formatted" for item in written)
    for path in root.glob("*.csv"):
        content = path.read_text(encoding="utf-8")
        assert "\r\n" not in content

    current = format_directory(str(root), write=True)
    assert all(item["status"] == "current" for item in current)


def test_branch_mask_all_zero_passes_canonical_contract():
    from xcov.backend import _branch_mask_hint
    from xcov.coverage_contract import _canonical_branch_mask

    hint = _branch_mask_hint("00")
    assert hint == {"encoding": "multi_bit", "one_positions": []}
    canonical = _canonical_branch_mask(hint, "NPI_CONTRACT_VIOLATION", "npi", 0)
    assert canonical == {"encoding": "multi_bit", "one_positions": []}


def test_portable_csv_row_and_gap_csv_rows_canonical_values():
    from xcov.actions import _gap_csv_rows
    from xcov.backend import _portable_csv_row, _scope_matches

    assert_row = _portable_csv_row({
        "metric": "assert",
        "scope": "top.u_dut",
        "type": "npiCovAssert",
        "name": "a_req",
        "full_name": "top.u_dut.a_req",
        "evidence": {"file": "dut.sv", "line": 42},
    })
    assert assert_row is not None
    assert assert_row["assertion_kind"] == "assertion"

    toggle_row = _portable_csv_row({
        "metric": "toggle",
        "scope": "top.u_dut",
        "toggle_signal": "valid",
        "toggle_bit": "valid[0]",
        "toggle_transition": "0->1",
        "name": "0 -> 1",
        "evidence": {"file": "dut.sv", "line": None},
    })
    assert toggle_row is not None
    assert toggle_row["object"] == "valid[0]"
    assert toggle_row["bin"] == "0->1"
    assert toggle_row["line"] == ""

    gap_rows = _gap_csv_rows({
        "metric": "assert",
        "source_files": ["dut.sv"],
        "targets": [],
        "gap": {
            "scope": "top.u_dut",
            "full_name": "top.u_dut.c_seq",
            "type": "npiCovCoverSequence",
            "line": 88,
        },
        "group": {},
    })
    assert gap_rows[0]["assertion_kind"] == "cover_sequence"

    assert _scope_matches("top.u_a", "top.u_a") is True
    assert _scope_matches("top.u_a.sub", "top.u_a") is True
    assert _scope_matches("top.u_a::cg", "top.u_a") is True
    assert _scope_matches("top.u_ab", "top.u_a") is False


def test_gap_export_parses_non_top_and_package_assert_gaps():
    from xcov.gap_export import _parse_assert_gaps

    text = (
        "Assertions Uncovered:\n"
        "tb_top.u_dut.a_fail 0 1 0 1\n"
        "pkg::a_pkg 0 2 0 2\n"
        "-------------------------\n"
    )
    rows = _parse_assert_gaps(text)
    assert len(rows) == 2
    assert rows[0]["scope"] == "tb_top.u_dut" and rows[0]["name"] == "a_fail"
    assert rows[1]["scope"] == "pkg" and rows[1]["name"] == "a_pkg"


def test_code_export_handles_extra_columns_and_missing_source_at():
    from xcov.code_export import _instance_has_no_self_metric, _line_groups

    modinfo = (
        "Module Instance : top.u_dut\n"
        "Instance :\n\n"
        "SCORE  LINE   COND   TOGGLE FSM    BRANCH ASSERT GROUP\n"
        "50.00  --     50.00  50.00  --     50.00  100.00 80.00\n"
    )
    assert _instance_has_no_self_metric(modinfo, "top.u_dut", "line") is True
    assert _instance_has_no_self_metric(modinfo, "top.u_dut", "assert") is False

    section = (
        "ALWAYS 10 2 1 50.00\n"
        "12  0/1  ==>  x = 1;\n"
    )
    groups = _line_groups(section, [])
    assert len(groups) == 1
    assert groups[0]["uncovered"][0]["at"] is None
    assert groups[0]["uncovered"][0]["statement"] == "x = 1;"
