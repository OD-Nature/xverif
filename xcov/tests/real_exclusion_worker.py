from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import sys

from xcov.actions import Dispatcher
from xcov.backend import CanonicalCoverageBackend, NpiCoverageBackend
from xcov.coverage_contract import coverage_identity_for_row
from xcov.session import XcovSession


SCORE_TYPES = {
    "line": {"npiCovStmtBin"},
    "toggle": {"npiCovToggleBin"},
    "branch": {"npiCovBranchBin"},
    "condition": {"npiCovConditionBin"},
    "fsm": {"npiCovTransBin"},
    "assert": {"npiCovAssert", "npiCovCoverProperty", "npiCovCoverSequence"},
    "functional": {"npiCovCoverBin"},
}


def _target(rows: list[dict], metric: str, *, uncovered: bool = False) -> dict:
    candidates = [
        row
        for row in rows
        if row["metric"] == metric
        and row["type"] in SCORE_TYPES[metric]
        and (row["coverable"] or 0) > 0
    ]
    if uncovered:
        candidates = [
            row for row in candidates
            if (row["covered"] or 0) < (row["coverable"] or 0)
        ]
    if not candidates:
        raise RuntimeError(f"fixture has no {'uncovered ' if uncovered else ''}{metric} score object")
    return candidates[0]


def _excluded_objects(
    backend: CanonicalCoverageBackend, *, expected_ref: str | None = None,
) -> set[str]:
    rows = backend.items(test="merged")
    # The 2023 SDK can publish the same readable identity for distinct bins.
    # References are unique only within this session. Enumerate equal rows
    # in the full traversal before filtering to compare the same VDB on reopen.
    assert len({row["coverage_ref"] for row in rows}) == len(rows)
    occurrences: Counter[str] = Counter()
    excluded = set()
    excluded_refs = set()
    for row in rows:
        identity = json.dumps(coverage_identity_for_row(row), sort_keys=True)
        occurrences[identity] += 1
        if "excluded_at_report_time" in row["status"]:
            excluded.add(f"{occurrences[identity]}:{identity}")
            excluded_refs.add(row["coverage_ref"])
    if expected_ref is not None:
        assert expected_ref in excluded_refs
    return excluded


def run_default(vdb: str, output_dir: Path) -> dict:
    backend = CanonicalCoverageBackend(NpiCoverageBackend(vdb))
    session = XcovSession("cov", vdb, backend, backend.worker_kind, cache_dir=str(output_dir))
    dispatcher = Dispatcher()
    dispatcher.sessions.sessions[session.session_id] = session

    def request(action: str, args: dict) -> dict:
        return dispatcher.dispatch({
            "api_version": "xcov.v1", "action": action,
            "target": {"session_id": session.session_id}, "args": args,
        })

    def load(*paths: Path) -> dict:
        return request("exclude.load", {"paths": list(map(str, paths)), "allow_absolute_path": True})

    def export(path: Path) -> None:
        response = request("export.exclude", {"output": {"path": str(path), "allow_absolute_path": True}})
        assert response["ok"], response

    try:
        rows = backend.items(test="merged")
        matrix = {}
        targets = {}
        individual = {}
        inputs = {
            "line": output_dir / "first.el",
            "toggle": output_dir / "second.el",
            "branch": output_dir / "third.el",
            "assert": output_dir / "assert.el",
        }
        for metric in SCORE_TYPES:
            target = _target(rows, metric)
            ref = targets[metric] = target["coverage_ref"]
            added = backend.set_exclusion(ref, True)
            repeated = backend.set_exclusion(ref, True)
            if metric in inputs:
                individual[metric] = _excluded_objects(backend, expected_ref=ref)
                backend.save_exclusions(str(inputs[metric]))
            removed = backend.set_exclusion(ref, False)
            matrix[metric] = [added["status"], repeated["status"], removed["status"]]

        assert not _excluded_objects(backend)
        response = load(inputs["line"], inputs["toggle"])
        assert response["ok"], response
        union = individual["line"] | individual["toggle"]
        assert _excluded_objects(backend) == union
        export(output_dir / "persisted.el")

        # The first file changes the native state before the second fails.
        invalid = output_dir / "invalid.el"
        invalid.write_text("invalid!!!\n", encoding="utf-8")
        failed = load(inputs["branch"], invalid)
        assert not failed["ok"] and failed["error"]["code"] == "EXCLUSION_LOAD_FAILED", failed
        assert _excluded_objects(backend) == union
        assert session.loaded_el_file_count == 2

        removed = request("exclude.remove", {"coverage_refs": [targets["line"]]})
        assert removed["ok"] and removed["data"]["items"][0]["status"] == "changed", removed
        added = request("exclude.add", {"coverage_refs": [
            {"coverage_ref": targets["branch"], "reason": "fixture"},
        ]})
        assert added["ok"] and added["data"]["items"][0]["status"] == "changed", added
        edited = individual["toggle"] | individual["branch"]
        assert _excluded_objects(backend) == edited
        assert session.ensure_el_ready() == str(output_dir / "current.el")
        export(output_dir / "edited.el")
        return {"matrix": matrix, "union": sorted(union), "edited": sorted(edited),
                "assertion": sorted(individual["assert"])}
    finally:
        session.close(confirm_discard_reasons=True)


def run_strict(vdb: str) -> dict:
    backend = CanonicalCoverageBackend(
        NpiCoverageBackend(vdb, exclusion_policy="strict")
    )
    try:
        rows = backend.items(test="merged")
        result = {}
        for metric, types in SCORE_TYPES.items():
            covered = next(row for row in rows if row["metric"] == metric
                           and row["type"] in types and (row["coverable"] or 0) > 0
                           and row["covered"] == row["coverable"])
            uncovered = _target(rows, metric, uncovered=True)
            denied = backend.set_exclusion(covered["coverage_ref"], True)
            allowed = backend.set_exclusion(uncovered["coverage_ref"], True)
            result[metric] = {"covered": denied["status"], "uncovered": allowed["status"]}
        return result
    finally:
        backend.close()


def run_reopen(vdb: str, persisted: Path, *, load_first: bool = False) -> dict:
    backend = CanonicalCoverageBackend(NpiCoverageBackend(vdb))
    try:
        if load_first:
            backend.load_exclusions([str(persisted)])
            return {"first": sorted(_excluded_objects(backend)), "second": sorted(_excluded_objects(backend))}
        before = _excluded_objects(backend)
        backend.load_exclusions([str(persisted)])
        return {"before": sorted(before), "after": sorted(_excluded_objects(backend))}
    finally:
        backend.close()


def main() -> int:
    mode = sys.argv[1]
    vdb = sys.argv[2]
    if mode == "default":
        result = run_default(vdb, Path(sys.argv[3]))
    elif mode == "strict":
        result = run_strict(vdb)
    elif mode in ("reopen", "load-first"):
        result = run_reopen(vdb, Path(sys.argv[3]), load_first=(mode == "load-first"))
    else:
        raise RuntimeError(f"unknown mode: {mode}")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
