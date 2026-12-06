# A member value the conversion builds, lent to a recursive-alias parameter
# the callee writes through, is lent as the alias, not as the member.
from tpy import int32


type Tree = int32 | str | list[Tree]


def grow(t: Tree) -> int32:
    match t:
        case list() as xs:
            xs.append(0)
            return len(xs)
        case str() as s:
            return len(s)
        case _:
            return 0


def main() -> None:
    # The str literal is converted to the alias, then lent mutably.
    print("union lend", grow("hi"), grow(7))  # tpyc: ok
