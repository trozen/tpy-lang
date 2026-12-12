# A callable whose parameter is plain `P` may write through it, so it does
# not pass where the slot hands it a `readonly[P]` (either spelling of a
# readonly-taking callable does: readonly_param_twins part_callbacks).
# A designed restriction: docs/READONLY_DESIGN.md "Core rules".
from typing import Callable
from tpy import int32, readonly


class P:
    def __init__(self, w: int32) -> None:
        self.w = w


def grow(p: P) -> int32:
    p.w += 1
    return p.w


def run(f: Callable[[readonly[P]], int32], q: readonly[P]) -> int32:
    return f(q)


def main() -> None:
    print(run(grow, P(5)))  # tpyc: error(/'grow' cannot be passed as Callable\[\[readonly\[P\]\], int32\]: its parameter 'p' is P and would receive readonly\[P\]/)


main()
