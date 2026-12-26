"""How much work something is, for the tests that it grows with the size only."""

from __future__ import annotations

import sys
from collections.abc import Callable
from types import FrameType
from typing import Any


def work(f: Callable[[], object]) -> int:
    """How many instructions of the interpreter `f` takes, which no other load
    on the machine changes."""
    count = 0

    def trace(frame: FrameType, event: str, arg: object) -> Any:
        nonlocal count
        frame.f_trace_opcodes, frame.f_trace_lines = True, False
        count += event == "opcode"
        return trace

    before = sys.gettrace()
    # Python looks once, in `settrace`, whether any frame asks for this.
    sys._getframe().f_trace_opcodes = True
    sys.settrace(trace)
    try:
        f()
    finally:
        sys.settrace(before)
    return count
