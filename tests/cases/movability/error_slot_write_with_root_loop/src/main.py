# A `with` manager in a loop, read after the loop through its target, moves
# each pass's manager into storage declared ahead of the loop: refused for
# @nomove, with the loop's escape.
from tpy import int32, nomove


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __enter__(self) -> "P":
        return self

    def __exit__(self, exc_type: None, exc_val: None, exc_tb: None) -> None:
        pass


def f() -> int32:
    for i in range(2):
        with P(i) as v:  # tpyc: error(/cannot move a P into the .with. manager.s storage: P is not movable/)
            pass
    return v.n


print(f())
