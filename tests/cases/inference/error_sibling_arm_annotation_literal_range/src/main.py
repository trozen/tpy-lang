# An earlier arm's literal that does not fit the type a later sibling arm
# declares is refused with the literal's own diagnostic.
from tpy import int8


def f(c: bool) -> None:
    if c:
        x = 999  # tpyc: error(/Integer literal 999 is outside int8 range/)
    else:
        x: int8 = 1
    print(x)


f(True)
