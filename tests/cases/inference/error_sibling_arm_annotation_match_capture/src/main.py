# A match capture keeps per-case storage, so an annotation in a sibling case
# does not declare the captured name: it is refused as a later annotation.
from tpy import int32


def f(k: int32) -> None:
    match k:
        case x if x > 5:
            print(x)
        case _:
            x: float = 2.5  # tpyc: error(/'x' is already bound at line 7; an annotation goes on the first binding/)
            print(x)


f(1)
