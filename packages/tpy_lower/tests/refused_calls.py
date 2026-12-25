"""Which of the calls in `shapes` the compiler refuses, and what it says: it
stops at the first error, so every call is compiled on its own. Run this file
to write `refused_calls.txt` again."""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import shapes
from compiled import compiled

FILE = Path(__file__).with_suffix(".txt")


def error(g: shapes.Given) -> str | None:
    with TemporaryDirectory() as d:
        path = Path(d) / "main.py"
        path.write_text(shapes.calling_source([g]))
        try:
            with compiled(path):
                return None
        except Exception as e:  # whatever stops the compiler is its answer
            return str(e)


def recorded() -> dict[str, str]:
    lines = FILE.read_text().splitlines()
    return dict(line.split(": ", 1) for line in lines)


if __name__ == "__main__":
    given = list(shapes.calls())
    with ProcessPoolExecutor(4) as pool:
        errors = list(pool.map(error, given, chunksize=8))
    FILE.write_text("".join(f"{g.name}: {e}\n" for g, e in zip(given, errors) if e is not None))
