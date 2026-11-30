# `copy()` of a narrowed generic `T | None` parameter copies its payload,
# as the concrete twin's `copy()` does: a class copy is its own object (the
# caller's mutation after the copy does not reach it), and a `bool` payload
# holding `False` stays `False`.
from tpy import Own, copy, int32

from fixtures import C


# `-> Own[T | None]` result.
def own_opt[T](o: T | None) -> Own[T | None]:
    if o is None:
        return None
    return copy(o)  # the payload's copy  # tpyc: ok


# `-> Own[T]` result.
def own_plain[T](o: T | None) -> Own[T]:
    if o is None:
        raise ValueError("absent")
    return copy(o)  # the payload's copy  # tpyc: ok


# A local bound to the copy.
def local_copy[T](o: T | None, out: list[T]) -> None:
    if o is not None:
        c = copy(o)  # the payload's copy  # tpyc: ok
        out.append(c)


# An element appended as the copy.
def append_copy[T](o: T | None, out: list[T]) -> None:
    if o is not None:
        out.append(copy(o))  # the payload's copy  # tpyc: ok


def main() -> None:
    c = C(1)
    oc: C | None = c
    a = own_opt(oc)
    b = own_plain(oc)
    cs: list[C] = []
    local_copy(oc, cs)
    append_copy(oc, cs)
    c.n = 9
    print("copy_class", a, b, cs[0], cs[1], c)
    i: int32 | None = 5
    ints: list[int32] = []
    local_copy(i, ints)
    append_copy(i, ints)
    print("copy_int", own_opt(i), own_plain(i), ints)
    f: bool | None = False
    bools: list[bool] = []
    local_copy(f, bools)
    append_copy(f, bools)
    print("copy_false", own_opt(f), own_plain(f), bools)
