# The copy an inner loop's repeated read makes is the class's own `__copy__`:
# one per read, 4 here, and none made around it.
from typing import Iterator
from tpy import int32, Own


class Told:
    n: int32

    def __init__(self, n: int32):
        self.n = n

    def __copy__(self) -> Own["Told"]:
        print("copy", self.n)
        return Told(self.n + 10)


def tolds() -> Iterator[Own[Told]]:
    yield Told(1)
    yield Told(2)


def main() -> None:
    rows = [[t for _ in range(2)] for t in tolds()]  # tpyc: warning(/copies Told into owned storage/)
    print([[t.n for t in row] for row in rows])


main()
