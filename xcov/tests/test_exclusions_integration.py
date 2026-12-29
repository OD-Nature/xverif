"""Exercise exclusion editing and persistence with one native worker per test."""
from __future__ import annotations

from pathlib import Path

import pytest

from xcov.actions import Dispatcher
from xcov.backend import NpiCoverageBackend
from xcov.exclusions_csv import parse_directory, resolve_documents
from xcov.protocol import render_xout
from xcov.session import SessionManager


@pytest.fixture
def dispatcher(xverif_fixture, request):
    vdb = xverif_fixture("xcov.exclusion") / "exclusion.vdb"
    dispatcher = Dispatcher(SessionManager(NpiCoverageBackend))
    response = dispatcher.dispatch({
        "api_version": "xcov.v1",
        "action": "session.open",
        "target": {"vdb": str(vdb)},
        "args": {"name": "cov", "exclusion_policy": getattr(request, "param", "default")},
    })
    assert response["ok"], response.get("error")
    try:
        yield dispatcher
    finally:
        dispatcher.sessions.close("cov", confirm_discard_reasons=True)


def _request(
    dispatcher: Dispatcher,
    action: str,
    args: dict | None = None,
    *,
    session: bool = True,
) -> dict:
    request = {
        "api_version": "xcov.v1",
        "action": action,
        "args": args or {},
    }
    if session:
        request["target"] = {"session_id": "cov"}
    return dispatcher.dispatch(request)


def _line_coverage_ref(dispatcher: Dispatcher) -> str:
    rows = dispatcher.sessions.get("cov").backend.items(metrics=["line"])
    row = next(item for item in rows if (item.get("evidence") or {}).get("line") == 72)
    return row["coverage_ref"]


def test_csv_resolve_is_exact_and_reports_missing(dispatcher, tmp_path, write_exclusion_csvs):
    root = tmp_path / "coverage_exclusions"
    write_exclusion_csvs(root)
    items = dispatcher.sessions.get("cov").backend.items()
    rows = resolve_documents(parse_directory(root), items)
    statuses = {row["coverage_kind"]: row["status"] for row in rows}
    assert statuses["code"] == "matched", f"unexpected statuses: {statuses}"
    assert statuses["assertion"] == "matched"
    # 修改 line 为一个不存在的行号
    code_path = root / "code_exclusions.csv"
    code_path.write_text(
        code_path.read_text(encoding="utf-8").replace(
            "top,line,72",
            "top,line,99999",
        ),
        encoding="utf-8",
    )
    rows = resolve_documents(parse_directory(root), items)
    code_row = next(r for r in rows if r["coverage_kind"] == "code")
    assert code_row["status"] == "missing"


def test_native_exclusion_add_remove_export_load_and_unload(dispatcher, tmp_path, monkeypatch):
    monkeypatch.setenv("XVERIF_XCOV_EXPORT_ROOTS", str(tmp_path))
    coverage_ref = _line_coverage_ref(dispatcher)
    entry = {"coverage_ref": coverage_ref, "reason": "该行仅用于验证 exclusion 生命周期"}

    added = _request(dispatcher, "exclude.add", {"coverage_refs": [entry]})
    assert added["data"]["items"][0]["status"] == "changed"
    ref = added["data"]["items"][0]["coverage_ref"]

    again = _request(dispatcher, "exclude.add", {"coverage_refs": [entry]})
    assert again["data"]["items"][0]["status"] == "already_in_state"

    output = tmp_path / "saved.el"
    exported = _request(
        dispatcher,
        "export.exclude",
        {"output": {"path": str(output), "allow_absolute_path": True}},
    )
    assert exported["ok"] is True
    assert exported["summary"]["native_entry_count_known"] is False
    assert exported["summary"]["session_reason_record_count"] == 1

    removed = _request(
        dispatcher, "exclude.remove",
        {"coverage_refs": [coverage_ref]},
    )
    assert removed["data"]["items"][0]["status"] == "changed"

    loaded = _request(
        dispatcher, "exclude.load",
        {"paths": [str(output)], "allow_absolute_path": True},
    )
    assert loaded["ok"] is True

    unloaded = _request(dispatcher, "exclude.unload_all", {"confirm": True})
    assert unloaded["data"]["items"][0]["after_count"] == 0


def test_exclusion_selector_input_is_rejected_by_public_schema(dispatcher):
    response = _request(dispatcher, "exclude.add", {"selectors": [{
        "metric": "line", "scope": "top", "file": "exclusion_fixture.sv",
        "line": 72, "reason": "旧 selector 路线必须拒绝",
    }]})
    assert response["ok"] is False
    assert response["error"]["code"] == "SCHEMA_INVALID"
    assert response["error"]["detail.path"] == "$.args.selectors"


def test_csv_export_persists_session_reasons_and_rejects_conflicting_merge(
    dispatcher, tmp_path, monkeypatch,
):
    monkeypatch.setenv("XVERIF_XCOV_EXPORT_ROOTS", str(tmp_path))
    coverage_ref = _line_coverage_ref(dispatcher)
    entry = {"coverage_ref": coverage_ref, "reason": "第一版排除原因"}
    added = _request(dispatcher, "exclude.add", {"coverage_refs": [entry]})
    assert added["data"]["items"][0]["metadata_status"] == "created"

    directory = tmp_path / "exported_csv"
    exported = _request(
        dispatcher, "exclude.csv.export",
        {"directory": str(directory), "allow_absolute_path": True},
    )
    assert exported["ok"] is True
    assert exported["summary"]["exported_session_record_count"] == 1
    code = parse_directory(directory)[0]
    assert code.groups[0].rows[0]["reason"] == "第一版排除原因"

    entry["reason"] = "更新后的排除原因"
    updated = _request(dispatcher, "exclude.add", {"coverage_refs": [entry]})
    assert updated["data"]["items"][0]["metadata_status"] == "updated"
    before = {path.name: path.read_text(encoding="utf-8") for path in directory.iterdir()}
    conflict = _request(
        dispatcher, "exclude.csv.export",
        {"directory": str(directory), "allow_absolute_path": True},
    )
    assert conflict["ok"] is False
    assert conflict["error"]["code"] == "EXCLUSION_REASON_CONFLICT"
    assert {path.name: path.read_text(encoding="utf-8") for path in directory.iterdir()} == before


def test_el_import_warns_that_reason_is_not_available_to_csv_export(
    dispatcher, tmp_path, monkeypatch,
):
    monkeypatch.setenv("XVERIF_XCOV_EXPORT_ROOTS", str(tmp_path))
    coverage_ref = _line_coverage_ref(dispatcher)
    _request(dispatcher, "exclude.add", {"coverage_refs": [{
        "coverage_ref": coverage_ref, "reason": "仅用于生成原生 EL",
    }]})
    el_path = tmp_path / "native.el"
    _request(
        dispatcher, "export.exclude",
        {"output": {"path": str(el_path), "allow_absolute_path": True}},
    )
    _request(dispatcher, "exclude.unload_all", {"confirm": True})
    _request(
        dispatcher, "exclude.load",
        {"paths": [str(el_path)], "allow_absolute_path": True},
    )
    exported = _request(
        dispatcher, "exclude.csv.export",
        {"directory": str(tmp_path / "csv"), "allow_absolute_path": True},
    )
    assert exported["summary"]["el_reason_unknown"] is True
    native = _request(
        dispatcher, "export.exclude",
        {"output": {"path": str(tmp_path / "roundtrip.el"), "allow_absolute_path": True}},
    )
    assert native["summary"]["loaded_el_file_count"] == 1
    assert native["summary"]["native_entry_count_known"] is False
    assert any("EL" in warning and "reason" in warning for warning in exported["warnings"])


@pytest.mark.parametrize("dispatcher", ["strict"], indirect=True)
def test_strict_policy_rejects_covered_object(dispatcher):
    rows = dispatcher.sessions.get("cov").backend.items(metrics=["line"])
    ref = next(row["coverage_ref"] for row in rows
               if row["type"] == "npiCovStmtBin" and row["covered"] == row["coverable"]
               and row["covered"] > 0 and "excluded" not in row["status"])
    response = _request(dispatcher, "exclude.add", {
        "coverage_refs": [{"coverage_ref": ref, "reason": "严格策略验证"}],
    })
    assert response["ok"] is False
    assert response["error"]["code"] == "EXCLUSION_APPLY_FAILED"
    assert response["error"]["detail.successful_count"] == 0
    assert response["error"]["detail.rollback_performed"] is True
    assert "未生效任何条目" in response["error"]["message"]


def test_coverage_ref_is_session_local(dispatcher):
    items = dispatcher.sessions.get("cov").backend.items()
    refs = [item["coverage_ref"] for item in items if "coverage_ref" in item]
    assert len(refs) >= 2
    assert all(ref.startswith("xcovref.v1:") for ref in refs)
    # 每个 coverage_ref 应该唯一
    assert len(set(refs)) == len(refs), "coverage_ref 存在重复"


def test_compile_time_exclusion_is_immutable_on_remove(dispatcher):
    # 找到 VDB 中已有的 compile-time excluded 项
    compile_time_refs = [
        row["coverage_ref"]
        for row in dispatcher.sessions.get("cov").backend.items()
        if "excluded_at_compile_time" in row.get("status", [])
    ]
    assert len(compile_time_refs) > 0, "VDB 中没有 compile-time excluded 项"
    ref = compile_time_refs[0]

    response = _request(
        dispatcher,
        "exclude.remove",
        {"coverage_refs": [ref]},
    )
    assert response["data"]["items"][0]["status"] == "immutable_compile_time"
    assert response["data"]["items"][0]["after"] is False


def test_csv_compile_publishes_four_files_and_loads_union(
    dispatcher, tmp_path, monkeypatch, write_exclusion_csvs,
):
    monkeypatch.setenv("XVERIF_XCOV_EXPORT_ROOTS", str(tmp_path))
    root = tmp_path / "coverage_exclusions"
    output = tmp_path / "native"
    write_exclusion_csvs(root)
    response = _request(
        dispatcher,
        "exclude.csv.compile",
        {
            "directory": str(root),
            "output_directory": str(output),
            "allow_absolute_path": True,
        },
    )
    assert response["ok"] is True, response.get("error")
    assert {path.name for path in output.iterdir()} == {
        "code.el",
        "functional.el",
        "assertion.el",
        "container.el",
    }
    session = dispatcher.sessions.get("cov")
    assert session._el_dirty
    working_el = session.ensure_el_ready()
    assert working_el and Path(working_el).stat().st_size > 0


def test_csv_apply_resolves_and_returns_setter_outcomes(dispatcher, tmp_path, write_exclusion_csvs):
    root = tmp_path / "coverage_exclusions"
    write_exclusion_csvs(root)
    response = _request(
        dispatcher,
        "exclude.csv.apply",
        {"directory": str(root)},
    )
    assert response["ok"] is True, response.get("error")
    assert [row["status"] for row in response["data"]["items"]] == [
        "changed",
        "changed",
        "changed",
    ]
    session = dispatcher.sessions.get("cov")
    assert session._el_dirty
    working_el = session.ensure_el_ready()
    assert working_el and Path(working_el).stat().st_size > 0


def test_csv_compile_failure_does_not_publish_partial_artifacts(
    dispatcher, tmp_path, monkeypatch, write_exclusion_csvs,
):
    monkeypatch.setenv("XVERIF_XCOV_EXPORT_ROOTS", str(tmp_path))
    root = tmp_path / "coverage_exclusions"
    output = tmp_path / "native"
    write_exclusion_csvs(root)
    code = root / "code_exclusions.csv"
    code.write_text(
        code.read_text(encoding="utf-8").replace(
            "top,line,72",
            "top,line,99999",
        ),
        encoding="utf-8",
    )
    output.mkdir()
    for kind in ("code", "functional", "assertion"):
        (output / f"{kind}.el").write_text("previous\n", encoding="utf-8")
    response = _request(
        dispatcher,
        "exclude.csv.compile",
        {
            "directory": str(root),
            "output_directory": str(output),
            "allow_absolute_path": True,
        },
    )
    assert response["ok"] is False
    assert response["error"]["code"] == "EXCLUSION_RESOLVE_FAILED"
    assert all(
        (output / f"{kind}.el").read_text(encoding="utf-8") == "previous\n"
        for kind in ("code", "functional", "assertion")
    )


def test_exclusion_action_xout_is_human_readable(dispatcher, tmp_path, write_exclusion_csvs):
    root = tmp_path / "coverage_exclusions"
    write_exclusion_csvs(root)
    response = dispatcher.dispatch({
        "api_version": "xcov.v1",
        "action": "exclude.csv.validate",
        "target": {"session_id": "cov"},
        "args": {"directory": str(root)},
    })
    output = render_xout(response)
    assert "summary:\n" in output
    assert "pointer\tkind\tvalue" not in output


def test_csv_validate_reports_object_errors_and_truncation(
    dispatcher, tmp_path, write_exclusion_csvs,
):
    root = tmp_path / "coverage_exclusions"
    write_exclusion_csvs(root)
    code = root / "code_exclusions.csv"
    code.write_text(
        code.read_text(encoding="utf-8")
        + "".join(
            f"top,line,{99990 + index},,,unreachable\n"
            for index in range(12)
        ),
        encoding="utf-8",
    )

    response = _request(
        dispatcher,
        "exclude.csv.validate",
        {"directory": str(root)},
    )
    assert response["ok"] is True, response.get("error")
    summary = response["summary"]
    assert summary["total_count"] >= 11
    assert summary["returned_count"] == 10
    assert summary["response_truncated"] is True
    assert summary["truncation_scopes"] == ["data.items"]
    assert len(response["data"]["items"]) == 10


def test_exclude_add_stale_reference_rolls_back_atomically(dispatcher):
    stale = "xcovref.v1:" + "0" * 64
    response = _request(
        dispatcher,
        "exclude.add",
        {"coverage_refs": [{"coverage_ref": stale, "reason": "stale"}]},
    )
    assert response["ok"] is False
    error = response["error"]
    assert error["code"] == "EXCLUSION_APPLY_FAILED"
    assert error["detail.atomic_result"] == "none_applied"
    assert error["detail.rollback_performed"] is True
    assert error["detail.successful_count"] == 0


def test_native_functional_filter_skips_unrequested_groups(dispatcher):
    backend = dispatcher.sessions.get("cov").backend
    assert backend.functional_items_filtered({"absent_group"}) == []


def test_csv_validate_handles_valid_non_code_rows_and_container_errors(
    dispatcher, tmp_path, write_exclusion_csvs,
):
    root = tmp_path / "coverage_exclusions"
    write_exclusion_csvs(root)
    response = _request(
        dispatcher,
        "exclude.csv.validate",
        {"directory": str(root)},
    )
    assert response["ok"] is True, response.get("error")
    assert response["summary"]["total_count"] == 0, response["data"]["items"]

    (root / "container_exclusions.csv").write_text(
        "# schema_version=xcov-container-exclusions.v1\n"
        "# coverage_kind=container\n"
        "target_kind,scope,covergroup,item,expansion_root,reason\n"
        "instance,top.no_such_inst,,,top.no_such_inst,missing container\n",
        encoding="utf-8",
    )
    container_resp = _request(
        dispatcher,
        "exclude.csv.validate",
        {"directory": str(root)},
    )
    assert container_resp["ok"] is True, container_resp.get("error")
    assert container_resp["summary"]["total_count"] == 1
    item = container_resp["data"]["items"][0]
    assert item["coverage_kind"] == "container"
    assert item["error_type"] == "OBJECT_NOT_FOUND"
    assert "source_file" not in item


def test_exclude_add_exports_malformed_json_reports_export_file_invalid(dispatcher, tmp_path):
    bad_file = tmp_path / "bad.json"
    bad_file.write_text('["not", "an", "object"]', encoding="utf-8")
    response = _request(
        dispatcher,
        "exclude.add",
        {
            "exports": [
                {
                    "path": str(bad_file),
                    "items": [{"gap_id": "L0001", "reason": "bad json"}],
                }
            ]
        },
    )
    assert response["ok"] is False
    assert response["error"]["code"] == "EXCLUSION_EXPORT_PREFLIGHT_FAILED"
    assert any(
        err.get("code") == "EXPORT_FILE_INVALID"
        for err in response["error"].get("detail.errors", [])
    )
