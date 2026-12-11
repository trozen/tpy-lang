# A plain-function generic recursive-alias local aliasing a parameter, rebound
# to None: refused (BUGS.md#recursive-alias-local-fresh-rebind-rejects).
from tpy import int32

type MaybeTree[T] = None | T | list[MaybeTree[T]]


def count(p: MaybeTree[int32], c: bool) -> int32:
    x = p
    if c:
        x = None  # tpyc: error(/reseat\.borrow_source/)
    xs: list[MaybeTree[int32]] = []
    xs.append(x)
    return len(xs)


def main() -> None:
    t: MaybeTree[int32] = 42
    print(count(t, True))


main()
