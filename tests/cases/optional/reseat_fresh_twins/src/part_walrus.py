# The walrus forms of the same writes: a rebinding walrus of an Optional local
# from an `Own[T | None]` call (in an `if` and a `while` head), a select and a
# comprehension, and a walrus into an Optional binding the `try` hoists.
from tpy import int32
from fixtures import A, make_opt, show


def rebinding() -> None:
    # walrus: rebinds a declared Optional local from an Own[T | None] call
    x: A | None = A(1)
    y = x
    if (x := make_opt(4)) is not None:  # tpyc: ok
        x.n += 1
    print("walrus", show(x), show(y))


def hoisted() -> None:
    # walrus into a binding declared ahead: the try hoists `p`
    try:
        if (p := make_opt(6)) is not None:  # tpyc: ok
            p.n += 1
    finally:
        print("hoisted finally")
    print("hoisted", show(p))


def while_head() -> None:
    # while head: a walrus from an Own[T | None] call, a new object each pass
    x: A | None = A(1)
    total = 0
    k = 3
    while (x := make_opt(k)) is not None:  # tpyc: ok
        total += x.n
        k -= 1
    print("while head", total, show(x))


def select(c: bool) -> None:
    # walrus from a fresh select
    x: A | None = A(1)
    y = x
    if (x := (A(2) if c else A(3))) is not None:  # tpyc: ok
        x.n += 10
    print("select", show(x), show(y))


def comprehension() -> None:
    # walrus from a comprehension into an Optional list local
    xs: list[int32] | None = [1]
    ys = xs
    if (xs := [i for i in range(4)]) is not None:  # tpyc: ok
        xs.append(7)
    print("walrus comp", -1 if xs is None else len(xs),
          -1 if ys is None else len(ys))


def main() -> None:
    rebinding()
    hoisted()
    while_head()
    select(True)
    select(False)
    comprehension()
