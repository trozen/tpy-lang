# Without the import each name is free: a module's own class or function.
from tpy import int32


class TextIO:
    n: int32

    def __init__(self) -> None:
        self.n = 0


class Range:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def open_text(t: TextIO) -> None:
    t.n += 1


def grow(r: Range) -> None:
    r.n += 10


def main() -> None:
    t = TextIO()
    open_text(t)
    r = Range(1)
    grow(r)
    print("own:", t.n, r.n)
