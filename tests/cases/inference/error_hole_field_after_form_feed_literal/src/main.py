# A form feed inside a string literal does not end a line: the refusal
# below is on the line the AST counts, and quotes the default as written.
from __future__ import annotations

SEP = "pagebreak"


class Point:
    def __init__(self, x: int) -> None:
        self.x = x


class F:
    p: _ = Point(1)  # tpyc: error(/field 'p' takes its type from its default; write the type/)

    def __init__(self) -> None:
        pass


print(SEP, F().p.x)
