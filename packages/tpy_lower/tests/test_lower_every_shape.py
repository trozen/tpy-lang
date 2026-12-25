"""Programs with every kind of declaration, compared with their whole text, so
that nothing a declaration says is lost unnoticed."""

from __future__ import annotations

from pathlib import Path

import pytest

from compiled import program, read
from tpy_lower import Declarations
from tpy_thir import FuncId, check, to_text

HERE = Path(__file__).parent


def shown(found: Declarations) -> str:
    """The parts about the program itself, then what is left out of it and why."""
    blocks = to_text(program(found)).split("\nmodule ")
    lines = [line for b in blocks if b.startswith("__main__\n") for line in b.splitlines()[1:]]
    for i, why in found.left_out.items():
        if i.module == "__main__":
            owner = i.owner if isinstance(i, FuncId) else None
            again = f"#{i.overload}" if isinstance(i, FuncId) and i.overload else ""
            lines.append(f"left out {owner + '.' if owner else ''}{i.name}{again}: {why}")
    return "\n".join(line for line in lines if line) + "\n"


@pytest.mark.parametrize("name", ["every_shape", "who_hands_over"])
def test_what_the_declarations_look_like(name: str) -> None:
    found = read(HERE / name / "main.py").declarations
    assert shown(found) == (HERE / name / "expected.txt").read_text()
    assert check(program(found)) == ()
