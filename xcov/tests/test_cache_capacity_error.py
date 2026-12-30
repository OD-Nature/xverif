"""Preserve cache admission failures through the public dispatcher."""
import os

import pytest

from xcov.actions import Dispatcher
from xcov.errors import XcovError
from xcov.schemas import validate_response
from xcov.urg_cache import DEFAULT_MAX_ENTRIES, _enforce_soft_capacity_before_build


def test_full_cache_preserves_error_and_details(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "environ", os.environ.copy())
    monkeypatch.delenv("XVERIF_XCOV_CACHE_MAX_ENTRIES", raising=False)
    monkeypatch.delenv("XVERIF_XCOV_CACHE_MAX_BYTES", raising=False)
    assert DEFAULT_MAX_ENTRIES == 128
    for i in range(DEFAULT_MAX_ENTRIES):
        entry = tmp_path / "entries" / f"{i:064x}"
        entry.mkdir(parents=True)
        (entry / "data").write_bytes(b"x")

    dispatcher = Dispatcher()
    monkeypatch.setattr(dispatcher.sessions, "open",
                        lambda *a, **kw: _enforce_soft_capacity_before_build(tmp_path))
    response = dispatcher.dispatch({
        "api_version": "xcov.v1", "request_id": "capacity-test",
        "action": "session.open", "target": {"vdb": "unused.vdb"},
        "args": {"name": "capacity_test"},
    })
    validate_response("session.open", response)
    assert not response["ok"]
    error = response["error"]
    assert error["code"] == "XCOV_CACHE_CAPACITY_EXCEEDED"
    assert error["detail.entry_count"] == error["detail.max_entries"] == DEFAULT_MAX_ENTRIES
    assert error["detail.size_bytes"] == DEFAULT_MAX_ENTRIES
    assert error["detail.max_bytes"] == 20 * 1024**3
    for key, invalid in (("entry_count", -1), ("size_bytes", -1), ("max_entries", 0), ("max_bytes", 0)):
        broken = {**response, "error": {**error, f"detail.{key}": invalid}}
        with pytest.raises(XcovError):
            validate_response("session.open", broken)
