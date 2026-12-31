from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

import pytest

from runner import CliRunner


def _request(cli_runner: CliRunner, request: dict[str, Any]):
    result = cli_runner.run(request, output_format="json", timeout_sec=180.0)
    assert not result.timed_out, result.stderr_raw
    return result


@pytest.mark.synthetic
@pytest.mark.waveform
@pytest.mark.regression
def test_vf_switch_fixture_stitches_segments(
    cli_runner: CliRunner, xverif_fixture: Any
) -> None:
    resources = xverif_fixture("xdebug.ai_complex_wave_vf")
    out = resources / "out"
    vf = out / "waves.vf"
    assert vf.is_file()

    text = vf.read_text(encoding="utf-8")
    assert text.startswith("@FSDB rc file Version 1.0\n")
    assert "FileType = switch" in text
    segments = re.findall(r"^File\d+ = (.+)$", text, flags=re.MULTILINE)
    assert len(segments) >= 2, text
    for segment in segments:
        segment_path = Path(segment)
        if not segment_path.is_absolute():
            segment_path = vf.parent / segment_path
        assert segment_path.is_file(), segment

    opened = _request(
        cli_runner,
        {
            "api_version": "xdebug.v1",
            "action": "session.open",
            "target": {
                "daidir": str(out / "simv.daidir"),
                "fsdb": str(vf),
            },
            "args": {"name": "vf_switch"},
        },
    )
    assert opened.ok, opened.response
    session_id = opened.response["session"]["session_id"]
    assert opened.response["session"]["mode"] == "combined"
    try:
        values = _request(
            cli_runner,
            {
                "api_version": "xdebug.v1",
                "action": "value.at",
                "target": {"session_id": session_id},
                "args": {
                    "signal": "ai_complex_top.counter_inc",
                    "times": ["95ns", "100ns", "105ns", "205ns", "484ns"],
                    "value_format": "hex",
                },
            },
        )
        assert values.ok, values.response
        samples = values.response["data"]["samples"]
        assert [sample["time"] for sample in samples] == [
            "95ns",
            "100ns",
            "105ns",
            "205ns",
            "484ns",
        ]
        assert {
            sample["values"][0]["value"] for sample in samples
        } == {"8'h05"}

        stable = _request(
            cli_runner,
            {
                "api_version": "xdebug.v1",
                "action": "signal.changes",
                "target": {"session_id": session_id},
                "args": {
                    "signal": "ai_complex_top.stable_sig",
                    "time_range": {"begin": "0ns", "end": "485ns"},
                },
            },
        )
        assert stable.ok, stable.response
        change_times = {
            change["time"] for change in stable.response["data"]["changes"]
        }
        assert not ({"100ns", "200ns", "300ns", "400ns"} & change_times), change_times
        assert stable.response["data"]["final_value"] == "1'h1"

        roots = _request(
            cli_runner,
            {
                "api_version": "xdebug.v1",
                "action": "scope.roots",
                "target": {"session_id": session_id},
                "args": {"source": "auto"},
            },
        )
        assert roots.ok, roots.response
        assert roots.response["summary"]["wave_count"] == 1
        assert roots.response["summary"]["design_count"] == 1
    finally:
        _request(
            cli_runner,
            {
                "api_version": "xdebug.v1",
                "action": "session.close",
                "target": {"session_id": session_id},
                "args": {"mode": "force"},
            },
        )


@pytest.mark.synthetic
@pytest.mark.waveform
@pytest.mark.regression
def test_vf_table_export_clock_column_and_segment_boundaries(
    cli_runner: CliRunner, xverif_fixture: Any, tmp_path: Path
) -> None:
    vf = xverif_fixture("xdebug.ai_complex_wave_vf") / "out/waves.vf"
    opened = _request(cli_runner, {
        "api_version": "xdebug.v1",
        "action": "session.open",
        "target": {"fsdb": str(vf)},
        "args": {"name": "vf_table_export"},
    })
    assert opened.ok, opened.response
    target = {"session_id": opened.response["session"]["session_id"]}
    clock = "ai_complex_top.clk"
    signals = ["ai_complex_top." + name for name in (
        "counter_inc", "event_race", "event_payload", "psel", "stable_sig",
    )]

    def export(columns, sample, row_count, **options):
        result = _request(cli_runner, {
            "api_version": "xdebug.v1",
            "action": "table.export",
            "target": target,
            "args": {
                "signals": columns,
                "time_range": {"begin": "90ns", "end": "410ns"},
                "sample": sample,
                "time_unit": "ns",
                "value_format": "dec",
                **options,
            },
        })
        assert result.ok, result.response
        summary = result.response["summary"]
        assert summary["row_count"] == row_count
        assert summary["total_count"] == summary["returned_count"] == row_count
        assert summary.keys().isdisjoint({
            "scan_complete", "analysis_complete", "response_truncated", "truncation_scopes",
        }), summary
        data = result.response["data"]
        assert data["time_column"] == "time(ns)"
        assert [column["path"] for column in data["columns"]] == columns
        return result.response

    def expected(ns, before=False):
        # ai_complex_top.sv drives these signals with nonblocking assignments.
        # The first counter change in this window precedes the 100ns switch.
        edge = ns - 1 if before else ns
        selected = any(start <= edge < start + 20 for start in (205, 235, 265))
        return [
            "4" if edge < 95 else "5",
            "0" if edge < 105 else "1",
            str(0 if edge < 105 else (0x5A if edge < 115 else 0x3C)),
            str(int(selected)),
            "1",
        ]

    try:
        times = range(95, 410, 10)
        for point in ("before", "after"):
            sample = {
                "kind": "clock_edge", "clock": clock, "edge": "posedge", "sample_point": point,
            }
            # Including the clock exercises the VF initial read in ClockSampleScanner.
            path = tmp_path / f"vf_{point}.csv"
            written = export([clock, *signals], sample, len(times),
                             output={"path": str(path), "file_format": "csv"})
            assert written["summary"]["status"] == "written"
            assert written["summary"]["output_bytes"] == path.stat().st_size
            with path.open(encoding="utf-8", newline="") as stream:
                header, *rows = csv.reader(stream)
            assert header == ["time(ns)", clock, *signals]
            clock_value = "0" if point == "before" else "1"
            assert rows == [
                [str(t), clock_value, *expected(t, before=point == "before")] for t in times
            ]

            # Omitting the clock allows the cached, interval-driven scan.
            preview = export(signals, sample, len(times), line_limit=len(times))
            assert preview["data"]["rows"] == [[time, *values] for time, _, *values in rows]

        # Sample at every switch itself as well as on both sides of the cut.
        ticks = range(90, 411, 5)
        period = export([clock, *signals], {"kind": "period", "period": "5ns"},
                        len(ticks), line_limit=len(ticks))
        assert period["data"]["rows"] == [
            [str(t), str((t // 5) % 2), *expected(t)] for t in ticks
        ]
    finally:
        closed = _request(cli_runner, {
            "api_version": "xdebug.v1",
            "action": "session.close",
            "target": target,
            "args": {"mode": "force"},
        })
        assert closed.ok, closed.response
