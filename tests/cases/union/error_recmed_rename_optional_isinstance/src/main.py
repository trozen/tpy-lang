# isinstance on `One | None`, where `One` renames an imported alias recursive
# through a class, is refused (BUGS.md#recmed-rename-optional-isinstance-refused).
from __future__ import annotations
from q import Box, One


def describe(x: One | None) -> str:
    b = isinstance(x, Box)  # tpyc: error(/isinstance\(\) is only supported on union types, got 'Expr \| None'/)
    return "wrap" if b else "other"


def main() -> None:
    w: One = 1
    print(describe(w))


main()
