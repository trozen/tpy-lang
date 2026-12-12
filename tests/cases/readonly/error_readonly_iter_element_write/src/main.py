# `iter()` takes a readonly list at a `@readonly` callee, and hands its
# elements back readonly: a write through one is refused.
# A designed restriction: docs/READONLY_DESIGN.md "`@readonly` decorator (shorthand)".
from tpy import readonly, int32


class P:
    def __init__(self, w: int32) -> None:
        self.w = w


@readonly
def bump(ps: list[P]) -> int32:
    n = 0
    for p in iter(ps):
        p.w = 99  # tpyc: error(/Cannot mutate readonly reference/)
        n += p.w
    return n


def main() -> None:
    ps = [P(1)]
    print(bump(ps), ps[0].w)


main()
