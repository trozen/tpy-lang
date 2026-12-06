# A min / max key that writes its argument is refused over a source whose
# elements the call copies (a generator): the key would write the copy
# where CPython writes the element (BUGS.md#minmax-writing-key-over-copying-source-refused).
from typing import Iterator


class P:
    v: int
    seen: int

    def __init__(self, v: int) -> None:
        self.v = v
        self.seen = 0


def touch(p: P) -> int:
    p.seen += 1
    return p.v


def walk(ps: list[P]) -> Iterator[P]:
    for p in ps:
        yield p


def main() -> None:
    xs = [P(4), P(2), P(6)]
    # The subject: the writing key over the generator's copied steps.
    lo = min(walk(xs), key=touch)  # tpyc: error(/key 'touch' writes its argument, but 'min' calls it on a copy of each element of this source/)
    print(lo.v)


main()
