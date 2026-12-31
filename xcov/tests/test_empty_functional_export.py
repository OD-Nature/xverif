"""Proof requirements for URG omitting the fully covered functional report."""
import hashlib
import json
import os
from pathlib import Path
import subprocess

import pytest

from xcov import urg_cache
from xcov.actions import Dispatcher
from xcov.errors import XcovError
from xcov.gap_export import prove_empty_functional_gaps
from xcov.schemas import validate_response
from xcov.urg_runner import UrgRunner
from xcov.urg_summary import functional_evidence_rows


def leaf(**updates):
    return {"node_kind": "Coverage Point", "covered": 256, "coverable": 256,
            "missing": 0, "analysis_complete": True, **updates}


def test_complete_points_and_cross():
    rows = [leaf(), leaf(node_kind="Cross Coverage")]
    assert prove_empty_functional_gaps(rows) == rows


@pytest.mark.parametrize("rows", [
    [], [leaf(covered=255, missing=1, coverage_pct=100.0)],
    [leaf(analysis_complete=False)], [leaf(coverable=None)],
    [leaf(covered=0, coverable=0)], [leaf(covered=256.0)],
    [leaf(missing=None)], [leaf(node_kind="Covergroup Variant")],
    [leaf(), leaf(node_kind="Cross Coverage", missing=1)],
    [leaf(), {"node_kind": "Covergroup Variant", "analysis_complete": False}],
    [leaf(covered=True, coverable=True)], [leaf(covered=-1, coverable=-1)],
])
def test_missing_unknown_rounded_and_empty_are_rejected(rows):
    with pytest.raises(XcovError) as caught:
        prove_empty_functional_gaps(rows)
    assert caught.value.code == "URG_ARTIFACT_MISSING"


def test_merged_type_does_not_prove_individual_instances_covered():
    xml = Path(__file__).resolve().parents[1] / "fixtures/functional_scores/reference/session.xml"
    rows = functional_evidence_rows(xml)
    selected = [r for r in rows if r["variant"] == "functional_scores::instances::cg"]
    assert any(row["node_kind"] == "Covergroup Variant" and row["missing"] == 0 for row in selected)
    assert any(row["instance"] and row["missing"] > 0 for row in selected)
    with pytest.raises(XcovError, match="missing grpinfo"):
        prove_empty_functional_gaps(rows, "functional_scores.instances")


def test_scoped_proof_checks_class_instances_inside_the_target():
    rows = [leaf(variant="top::local"), leaf(variant="pkg::cls::cg", instance="top.obj.g",
                                             covered=255, missing=1)]
    with pytest.raises(XcovError):
        prove_empty_functional_gaps(rows, "top")
    with pytest.raises(XcovError):
        prove_empty_functional_gaps(rows, "absent")


COMPLETE_XML = """<session>
  <metdef name="Group" type="ratio" builtin="1"/>
  <old_coverage>
    <scope type="Groups" name="top">
      <scope type="Cover Group" name="top::cg">
        <scope type="Covergroup Variant" name="top::cg">
          <metric name="Group" value="2/2" excl="0"/>
          <attr name="weight" value="1"/>
          <scope type="Coverage Point" name="cp">
            <metric name="Point" value="2/2" excl="0"/>
            <attr name="weight" value="1"/>
          </scope>
        </scope>
      </scope>
    </scope>
  </old_coverage>
</session>"""


@pytest.mark.parametrize("fault", ["missing_brief", "changed_xml", "changed_vdb", "changed_el",
                                   "directory", "empty_file", "missing_complete", "partial"])
def test_brief_report_omission_requires_verified_current_evidence(tmp_path, monkeypatch, fault):
    monkeypatch.setattr(os, "environ", os.environ.copy())
    monkeypatch.setattr(urg_cache, "_urg_identity", lambda: {"release": "fixture"})
    vdb = tmp_path / "case.vdb"
    vdb.mkdir()
    (vdb / "data").write_bytes(b"published")
    el = tmp_path / "input.el"
    el.write_text("original")
    xml = COMPLETE_XML if fault != "partial" else COMPLETE_XML.replace("2/2", "1/2")

    def omit_brief_report(self, argv, timeout):
        report = Path(argv[argv.index("-report") + 1])
        if "summary" in argv:
            report.mkdir(exist_ok=True)
            (report / "session.xml").write_text(xml)
            (report / "tests.txt").write_text(
                "Total tests in report: 1\nData from the following tests was used to generate this report\ncase\n")
        elif fault == "directory":
            (report / "grpinfo.txt").mkdir()
        elif fault == "empty_file":
            (report / "grpinfo.txt").touch()
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(UrgRunner, "run", omit_brief_report)
    dispatcher = Dispatcher()
    session = dispatcher.sessions.open(str(vdb), name="proof")
    try:
        session.set_el_path(str(el))
        session.backend.scope_functional_from_urg()
        entry = Path(session.backend.cache_info["entry"])
        if fault == "changed_xml":
            (entry / "report" / "session.xml").write_text(xml + "\n")
        elif fault == "changed_vdb":
            (vdb / "data").write_bytes(b"replaced")
        elif fault == "changed_el":
            el.write_text("changed")
        elif fault == "missing_complete":
            (entry / "COMPLETE").unlink()
        output = tmp_path / "published"
        action = "export.functional_coverage"
        rsp = dispatcher.dispatch({
            "api_version": "xcov.v1", "action": action,
            "target": {"session_id": session.session_id},
            "args": {"scope": "top", "output": {"path": str(output), "allow_absolute_path": True}},
        })
        validate_response(action, rsp)
        if fault != "missing_brief":
            assert not rsp["ok"] and rsp["error"]["code"] == "URG_ARTIFACT_MISSING", rsp
            assert Path(rsp["error"]["detail.diagnostic_path"]).is_dir()
            assert not output.exists()
            return
        assert rsp["ok"], rsp
        assert any("functional_empty_proof.json" in message for message in rsp["warnings"])
        assert not (output / "grpinfo.txt").exists()
        proof = json.loads((output / "functional_empty_proof.json").read_text())
        published_xml = (output / proof["summary_file"]).read_bytes()
        assert published_xml == xml.encode()
        assert proof["summary_sha256"] == hashlib.sha256(published_xml).hexdigest()
        assert proof["scope"] == "top" and len(proof["items"]) == 1
        result = rsp["data"]["structured"]
        assert result["gap_count"] == 0
        assert json.loads(Path(result["json"]).read_text())["gaps"] == []
        assert Path(result["xout"]).is_file()
    finally:
        dispatcher.sessions.close(session.session_id)
