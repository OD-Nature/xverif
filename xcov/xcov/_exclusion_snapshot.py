"""Replay report-time exclusions in a separate native worker before publication."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
from typing import TYPE_CHECKING, Callable, ContextManager

from .errors import XcovError

if TYPE_CHECKING:
    from .backend import NpiCoverageBackend


def write_exclusion_snapshot(
    path: str,
    expected: set[str],
    open_writer: Callable[[], ContextManager[NpiCoverageBackend]],
) -> None:
    """Publish an EL only after readback and confirmed shutdown of the writer."""
    with tempfile.TemporaryDirectory(dir=Path(path).parent, prefix=".xcov-el-") as stage:
        candidate = Path(stage) / "snapshot.el"
        with open_writer() as writer:
            writer._walk_report_exclusions(replay=expected)
            writer._save_native_exclusions(str(candidate))
            if not candidate.is_file() or candidate.is_symlink():
                raise XcovError("EXCLUSION_EXPORT_FAILED", "missing native exclusion snapshot")
            writer.unload_exclusions()
            writer.load_exclusions([str(candidate)])
            if writer._walk_report_exclusions() != expected:
                raise XcovError("EXCLUSION_EXPORT_FAILED", "reloaded EL has different report-time exclusions")
        os.replace(candidate, path)
