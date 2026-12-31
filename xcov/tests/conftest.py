"""Hermetic runtime roots for every xcov pytest item."""
from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolate_xcov_runtime_roots(monkeypatch, tmp_path):
    """Keep unit/real-suite runtime state out of the repository source tree."""

    monkeypatch.setenv("XVERIF_XCOV_CACHE_DIR", str(tmp_path / "xcov-cache"))
    monkeypatch.setenv("XVERIF_XCOV_LOG_DIR", str(tmp_path / "xcov-logs"))
    monkeypatch.setenv("XVERIF_XCOV_EXPORT_ROOTS", str(tmp_path))


@pytest.fixture
def write_exclusion_csvs():
    def _write_csvs(root: Path, *, code_reason: str = "不可达,恢复路径") -> None:
        """写三份 CSV 文件，scope/file/line 匹配真实 exclusion VDB 数据."""
        root.mkdir()
        # code: scope=top, metric=line, line=72 (en = 1; — 唯一匹配)
        quoted = io.StringIO()
        csv.writer(quoted, lineterminator="\n").writerow(
            ["top", "line", "72", "", "", code_reason]
        )
        (root / "code_exclusions.csv").write_text(
            "# schema_version=xcov-code-exclusions.v1\n"
            "# coverage_kind=code\n"
            "scope,metric,line,object,bin,reason\n\n"
            "# source_file=exclusion_fixture.sv\n"
            + quoted.getvalue(),
            encoding="utf-8",
        )
        # functional: scope=top, line=57, covergroup=top::behavior_cg, coverpoint=sel_cp, bin=other
        (root / "functional_exclusions.csv").write_text(
            "# schema_version=xcov-functional-exclusions.v1\n"
            "# coverage_kind=functional\n"
            "scope,line,covergroup,coverpoint,cross,bin,reason\n\n"
            "# source_file=exclusion_fixture.sv\n"
            "top,57,top::behavior_cg,sel_cp,,other,量产不支持\n",
            encoding="utf-8",
        )
        # assertion: scope=top.u_dut, line=40, assertion=a_no_unknown, assertion_kind=assertion
        (root / "assertion_exclusions.csv").write_text(
            "# schema_version=xcov-assertion-exclusions.v1\n"
            "# coverage_kind=assertion\n"
            "scope,line,assertion,assertion_kind,reason\n\n"
            "# source_file=exclusion_fixture.sv\n"
            "top.u_dut,40,a_no_unknown,assertion,复位阶段不采集\n",
            encoding="utf-8",
        )

    return _write_csvs
