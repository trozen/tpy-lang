# An Optional tuple element inside a list element binds with an element loan:
# an append warns.
from tpy import int32


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


def main() -> None:
    ts: list[tuple[Box | None, int32]] = [(Box(1), 1)]
    e = ts[0][0]  # tpyc: ok
    if e is not None:
        e.n += 4
        print(e.n)
    first = ts[0][0]
    if first is not None:
        print(first.n)
    ts.append((Box(2), 2))  # tpyc: warning(/Mutation of 'ts' while borrowed \('append' may invalidate references\)/)


main()
