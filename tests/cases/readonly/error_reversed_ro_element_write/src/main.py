# reversed() of a readonly list hands its elements back readonly: a write
# through one is refused, as in a `for` over the list itself.
from tpy import readonly


class P:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


def f(ps: readonly[list[P]]) -> None:
    for p in reversed(ps):
        p.v += 1  # tpyc: error(/Cannot mutate readonly reference/)


def main() -> None:
    ps = [P(3), P(7)]
    f(ps)
    print(ps[0].v)


main()
