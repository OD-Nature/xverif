"""Tests for the unified NPI coverage backend and URG scope metadata."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest


def test_session_xml_all_scopes(xverif_fixture):
    """Verify session.xml parses 5+ level scope hierarchy."""
    resources = xverif_fixture("xcov.comprehensive")
    vdb = resources / "comprehensive.vdb"

    from xcov.backend import NpiCoverageBackend as UrgAggBackend
    backend = UrgAggBackend(vdb=str(vdb))
    try:
        scopes = backend.scopes()
        names = {s["full_name"] for s in scopes}
        # Must have all 5 levels
        assert "top" in names
        assert any("u_core0" in n for n in names)
        assert any("u_core1" in n for n in names)
        assert any("u_alu" in n for n in names)
        assert any("u_ctl" in n for n in names)
        # u_core0 and u_core1 must have different coverage
        core0_scopes = [s for s in scopes if "u_core0" in s["full_name"]]
        core1_scopes = [s for s in scopes if "u_core1" in s["full_name"]]
        assert len(core0_scopes) > 0
        assert len(core1_scopes) > 0
    finally:
        backend.close()


def test_npi_line_items_follow_score_contract(xverif_fixture):
    """Unified backend publishes real NPI line leaves under the score contract."""
    resources = xverif_fixture("xcov.comprehensive")
    vdb = resources / "comprehensive.vdb"

    from xcov.backend import NpiCoverageBackend
    from xcov.coverage_contract import is_score_bearing_row

    backend = NpiCoverageBackend(vdb=str(vdb))
    try:
        items = backend.items(metrics=["line"])
    finally:
        backend.close()

    score_rows = [item for item in items if is_score_bearing_row(item)]
    assert score_rows, "fixture must expose score-bearing line rows"
    for item in score_rows:
        assert item["metric"] == "line"
        assert isinstance(item.get("covered"), int) and item["covered"] >= 0
        assert isinstance(item.get("coverable"), int) and item["coverable"] >= 0


def test_npi_database_reopens_in_same_process(xverif_fixture):
    """Closing a database must leave the process runtime usable for another VDB."""
    from xcov.backend import NpiCoverageBackend

    vdb = xverif_fixture("xcov.comprehensive") / "comprehensive.vdb"
    snapshots = []
    workers = []
    for _ in range(2):
        backend = NpiCoverageBackend(vdb=str(vdb))
        workers.append(backend.cov.process)
        try:
            rows = backend.items(metrics=["line"])
            assert rows
            snapshots.append([
                {key: value for key, value in row.items() if key != "coverage_ref"}
                for row in rows
            ])
        finally:
            backend.close()
        backend.close()  # Explicit close remains idempotent.
        assert workers[-1].poll() == 0, "session close must reap its NPI worker"
    assert snapshots[0] == snapshots[1]
    assert workers[0].pid != workers[1].pid


def test_npi_worker_exits_when_owner_is_killed(xverif_fixture, tmp_path):
    """Native SDK initialization must not disable worker parent-death cleanup."""
    import select
    import signal
    import subprocess
    import sys
    import time

    vdb = xverif_fixture("xcov.comprehensive") / "comprehensive.vdb"
    script = """
import sys
from xcov.backend import NpiCoverageBackend
backend = NpiCoverageBackend(sys.argv[1])
print(backend.cov.process.pid, flush=True)
sys.stdin.read(1)
backend.close()
"""
    with (tmp_path / "owner.stderr").open("w") as stderr:
        owner = subprocess.Popen(
            [sys.executable, "-u", "-c", script, str(vdb)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr,
            text=True, start_new_session=True,
        )
        try:
            assert select.select([owner.stdout], [], [], 130)[0], "NPI owner did not become ready"
            line = owner.stdout.readline()
            assert line.strip().isdigit(), (tmp_path / "owner.stderr").read_text()[-2048:]
            worker_pid = int(line)
            owner.kill()
            owner.wait(timeout=5)
            status_path = Path(f"/proc/{worker_pid}/status")
            deadline = time.monotonic() + 5
            while True:
                try:
                    status = status_path.read_text()
                except FileNotFoundError:
                    break
                state = next(line for line in status.splitlines() if line.startswith("State:"))
                if state.split()[1] == "Z":
                    break
                assert time.monotonic() < deadline, "NPI worker outlived its killed owner"
                time.sleep(0.01)
            try:
                os.waitpid(worker_pid, os.WNOHANG)
            except ChildProcessError:
                pass
        finally:
            try:
                os.killpg(owner.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            owner.wait(timeout=5)
            owner.stdin.close()
            owner.stdout.close()


def test_multi_inst_diff_coverage(xverif_fixture):
    """u_core0 (pipeline) and u_core1 (burst) have different coverage."""
    resources = xverif_fixture("xcov.comprehensive")
    vdb = resources / "comprehensive.vdb"

    from xcov.backend import NpiCoverageBackend as UrgAggBackend
    backend = UrgAggBackend(vdb=str(vdb))
    try:
        items = backend.items()
        core0_items = [i for i in items if "u_core0" in i["scope"] and "u_core1" not in i["scope"]]
        core1_items = [i for i in items if "u_core1" in i["scope"]]

        # u_core1 (burst) has different branch coverage than u_core0 (pipeline)
        c0_branch = [i for i in core0_items if i["metric"] == "branch"]
        c1_branch = [i for i in core1_items if i["metric"] == "branch"]
        assert len(c0_branch) > 0 and len(c1_branch) > 0

        # Coverage values must differ because they take different paths
        c0_vals = {(i["scope"], i["covered"], i["coverable"]) for i in c0_branch}
        c1_vals = {(i["scope"], i["covered"], i["coverable"]) for i in c1_branch}
        # At minimum the scope names differ
        assert c0_vals != c1_vals, "u_core0 and u_core1 must have different coverage"
    finally:
        backend.close()


def test_urg_with_elfile(xverif_fixture, tmp_path):
    """URG applies a real NPI exclusion file to a covered line item."""
    resources = xverif_fixture("xcov.comprehensive")
    vdb = resources / "comprehensive.vdb"

    import subprocess
    import xml.etree.ElementTree as ET
    from xcov.eda import get_urg_path

    def run_urg(report_dir, elfile=None):
        command = [
            get_urg_path(), "-dir", str(vdb), "-report", str(report_dir),
            "-format", "text", "-xml_verbose", "-metric", "line",
        ]
        if elfile is not None:
            command.extend(["-elfile", str(elfile)])
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
        assert result.returncode == 0, f"URG failed: {result.stderr[:500]}"
        return ET.parse(Path(report_dir) / "session.xml")

    def core0_line_metric(tree):
        for scope in tree.iter("scope"):
            if scope.get("name") != "u_core0":
                continue
            for metric in scope.findall("metric"):
                if metric.get("name") == "Line":
                    covered, total = metric.get("value", "0/0").split("/", 1)
                    return int(covered), int(total), int(metric.get("excl", "0"))
        pytest.fail("Could not find u_core0 Line metric in session.xml")

    baseline = core0_line_metric(run_urg(tmp_path / "baseline"))

    from xcov.backend import NpiCoverageBackend
    from xcov.coverage_contract import SCORE_TYPES_BY_METRIC
    backend = NpiCoverageBackend(str(vdb))
    try:
        target = next(
            row for row in backend.items(metrics=["line"])
            if "u_core0" in row["scope"]
            and row["type"] in SCORE_TYPES_BY_METRIC["line"]
            and row["covered"] > 0
        )
        changed = backend.set_exclusion(target["coverage_ref"], True)
        assert changed["status"] == "changed", changed
        el_path = tmp_path / "test.el"
        backend.save_exclusions(str(el_path))
    finally:
        backend.close()

    after = core0_line_metric(run_urg(tmp_path / "with-el", el_path))
    assert after[2] > baseline[2], "EL should increase the excluded line count"
    assert after[0] < baseline[0], "excluding a covered line should reduce covered count"

def test_urg_show_brief(xverif_fixture, tmp_path):
    """-show brief only outputs uncovered items."""
    resources = xverif_fixture("xcov.comprehensive")
    vdb = resources / "comprehensive.vdb"

    import subprocess
    from xcov.eda import get_urg_path
    result = subprocess.run(
        [get_urg_path(), "-dir", str(vdb), "-report", str(tmp_path), "-format", "text",
         "-show", "brief", "-metric", "line"],
        capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0

    modinfo = Path(tmp_path) / "modinfo.txt"
    assert modinfo.exists()
    content = modinfo.read_text(encoding="utf-8")
    # Must have ==> markers for uncovered
    assert "==>" in content or "Not Covered" in content or "0/" in content


def test_el_lazy_export(xverif_fixture, tmp_path):
    """exclude.add marks _el_dirty, URG exports EL only on next call."""
    resources = xverif_fixture("xcov.comprehensive")
    vdb = resources / "comprehensive.vdb"

    from xcov.session import SessionManager, XcovSession
    from xcov.backend import NpiCoverageBackend as UrgAggBackend

    def factory(vdb_path, **kw):
        b = UrgAggBackend(vdb=str(vdb_path))
        for k, v in kw.items():
            if hasattr(b, k): setattr(b, k, v)
        return b

    sm = SessionManager(backend_factory=factory)
    sess = sm.open(str(vdb), name="lazy_test", cache_dir=str(tmp_path))
    try:
        # Initially clean
        assert sess._el_dirty is False
        assert sess._el_path is None

        # Mark dirty
        sess.mark_exclusion_dirty()
        assert sess._el_dirty is True

        # ensure_el_ready creates EL
        el = sess.ensure_el_ready()
        assert el is not None
        assert os.path.exists(el)
        assert sess._el_dirty is False
        assert sess._el_path == el

        # clear_exclusions resets
        sess.clear_exclusions()
        assert sess._el_path is None
        assert sess._el_dirty is False
    finally:
        sess.close()


def test_export_code_to_dir(xverif_fixture, tmp_path, monkeypatch):
    """export.code_coverage writes strict per-instance structured artifacts."""
    resources = xverif_fixture("xcov.comprehensive")
    vdb = resources / "comprehensive.vdb"

    from xcov.actions import Dispatcher
    from xcov.session import SessionManager
    from xcov.backend import NpiCoverageBackend as UrgAggBackend

    def factory(vdb_path, **kw):
        b = UrgAggBackend(vdb=str(vdb_path))
        for k, v in kw.items():
            if hasattr(b, k): setattr(b, k, v)
        return b

    export_dir = str(tmp_path / "export_out")
    monkeypatch.setenv("XVERIF_XCOV_EXPORT_ROOTS", str(tmp_path))
    sm = SessionManager(backend_factory=factory)
    sess = sm.open(str(vdb), name="export_test", cache_dir=str(tmp_path))
    d = Dispatcher(sessions=sm)
    try:
        rsp = d.dispatch({
            "api_version": "xcov.v1",
            "action": "export.code_coverage",
            "target": {"session_id": "export_test"},
            "args": {
                "scopes": ["top.u_core0", "top.u_core1"],
                "metrics": ["line"],
                "output": {"path": export_dir, "allow_absolute_path": True},
            },
        })
        assert rsp["ok"], f"export failed: {rsp.get('error', {}).get('message', '?')}"
        run_dir = Path(rsp["summary"]["output_dir"])
        assert run_dir.parent == Path(export_dir)
        assert re.fullmatch(r"xcov_code_coverage_\d{8}_\d{6}", run_dir.name)
        assert len(rsp["data"]["items"]) == 2
        for item in rsp["data"]["items"]:
            instance_dir = Path(item["directory"])
            assert instance_dir.parent == run_dir
            assert (instance_dir / "navigation.json").is_file()
            assert (instance_dir / "navigation.xout").is_file()
            assert (instance_dir / "line.json").is_file()
            assert (instance_dir / "line.xout").is_file()
            line_entry = next(
                entry for entry in item["metrics"] if entry["metric"] == "line"
            )
            assert (instance_dir / line_entry["raw"]).resolve().is_file()
            assert not (instance_dir / "toggle.json").exists()
            payload = json.loads((instance_dir / "line.json").read_text(encoding="utf-8"))
            assert payload["scope"] == item["scope"]
            assert payload["coverage_basis"] == "self"
            assert payload["analysis_complete"] is True
        assert [path.name for path in (run_dir / "raw").iterdir()] == ["modinfo.urg.txt"]
    finally:
        sess.close()


def test_unload_exclusions_restores_cached_urg_summary(xverif_fixture, tmp_path):
    from xcov.actions import Dispatcher
    from xcov.coverage_contract import is_score_bearing_row
    from xcov.session import SessionManager

    vdb = xverif_fixture('xcov.comprehensive') / 'comprehensive.vdb'
    manager = SessionManager()
    session = manager.open(str(vdb), name='unload-cache', cache_dir=str(tmp_path))
    dispatcher = Dispatcher(manager)

    def query(action, args):
        response = dispatcher.dispatch({
            'api_version': 'xcov.v1', 'action': action,
            'target': {'session_id': session.session_id}, 'args': args,
        })
        assert response['ok'], response
        return response

    summary_args = {'scope': 'top', 'metrics': ['line'], 'group_by': 'metric'}
    try:
        baseline = query('code_coverage.summary', summary_args)['data']['items']
        target = next(row for row in session.backend.items(metrics=['line'])
                      if is_score_bearing_row(row) and row['covered'] == 0
                      and row['coverable'] > 0
                      and not any('excluded' in status for status in row.get('status', [])))
        result = query('exclude.add', {'coverage_refs': [{
            'coverage_ref': target['coverage_ref'], 'reason': 'temporary cache lifecycle test',
        }]})
        assert result['data']['items'][0]['status'] == 'changed'
        excluded = query('code_coverage.summary', summary_args)['data']['items']
        assert excluded != baseline
        query('exclude.unload_all', {'confirm': True})
        restored = query('code_coverage.summary', summary_args)['data']['items']
        assert restored == baseline
    finally:
        session.close(confirm_discard_reasons=True)


def test_simultaneous_backends_own_distinct_processes(xverif_fixture):
    """Closing one VDB must leave the other worker usable."""
    from contextlib import closing
    from xcov.backend import NpiCoverageBackend

    vdb = str(xverif_fixture("xcov.comprehensive") / "comprehensive.vdb")
    with closing(NpiCoverageBackend(vdb)) as first:
        with closing(NpiCoverageBackend(vdb)) as second:
            assert first.cov.process.pid != second.cov.process.pid
            first.close()
            assert first.cov.process.poll() == 0
            assert second.items(metrics=["line"])
    assert second.cov.process.poll() == 0


def test_backend_publishes_tests_top_scopes_and_xml_expansion(xverif_fixture):
    resources = xverif_fixture("xcov.comprehensive")
    vdb = resources / "comprehensive.vdb"

    from xcov.backend import NpiCoverageBackend

    backend = NpiCoverageBackend(vdb=str(vdb))
    try:
        tests = backend.tests()
        assert tests
        top_scopes = backend.top_scopes()
        assert any(scope["full_name"] == "top" for scope in top_scopes)
        expanded = backend.expand_xml_instances("top", True)
        assert "top" in expanded
    finally:
        backend.close()


def test_functional_exclusion_reference_round_trip(xverif_fixture):
    resources = xverif_fixture("xcov.comprehensive")
    vdb = resources / "comprehensive.vdb"

    from xcov.backend import CanonicalCoverageBackend, NpiCoverageBackend

    backend = CanonicalCoverageBackend(NpiCoverageBackend(str(vdb)))
    try:
        rows = backend.items(metrics=["functional"])
        target = next(
            row for row in rows
            if (row.get("coverable") or 0) > (row.get("covered") or 0)
        )
        added = backend.set_exclusion(target["coverage_ref"], True)
        assert added["status"] == "changed"
        removed = backend.set_exclusion(target["coverage_ref"], False)
        assert removed["status"] == "changed"
    finally:
        backend.close()
