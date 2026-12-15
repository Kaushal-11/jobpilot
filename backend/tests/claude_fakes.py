"""Fakes for `claude -p`. Tests never start the real CLI."""

import json
import subprocess
from collections.abc import Iterable
from pathlib import Path
from typing import Any


def cli_json(result: str, *, is_error: bool = False, subtype: str = "success") -> str:
    """What `claude -p --output-format json` prints for one answer."""
    return json.dumps(
        {
            "type": "result",
            "subtype": subtype,
            "is_error": is_error,
            "result": result,
            "session_id": "sess-test",
            "duration_ms": 1234,
        }
    )


class FakeClaude:
    """A ProcessRunner that replays queued answers and records every call."""

    def __init__(self, outputs: Iterable[str | BaseException], returncode: int = 0) -> None:
        self.outputs = list(outputs)
        self.returncode = returncode
        self.calls: list[dict[str, Any]] = []

    def __call__(
        self, cmd: list[str], stdin: str, timeout_s: float, cwd: Path
    ) -> "subprocess.CompletedProcess[str]":
        self.calls.append({"cmd": cmd, "stdin": stdin, "timeout_s": timeout_s, "cwd": cwd})
        if not self.outputs:
            raise AssertionError("FakeClaude ran out of answers")
        out = self.outputs.pop(0)
        if isinstance(out, BaseException):
            raise out
        return subprocess.CompletedProcess(cmd, self.returncode, stdout=out, stderr="")
