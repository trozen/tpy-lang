# A walrus over a fresh Optional in a generator loop whose target escapes
# the loop body (an alias outlives the iteration): its first write declares
# the name, as in the plain function with the same body, which refuses it
# (BUGS.md#escape-hoisted-walrus-rejected).
from typing import Iterator, Optional
from tpy import Own


class P:
    def __init__(self, v: int) -> None:
        self.v = v


def mko(v: int) -> Own[Optional[P]]:
    if v > 0:
        return P(v)
    return None


def gen(n: int) -> Iterator[int]:  # tpyc: error(/res\.cond:expr\.walrus/)
    keep: Optional[P] = None
    for i in range(n):
        # The walrus target `w` is hoisted out of the loop: `keep` aliases it.
        if (w := mko(i + 1)) is not None:
            if i == 0:
                keep = w
            yield w.v
    if keep is not None:
        yield keep.v


def main() -> None:
    print(list(gen(2)))


main()
