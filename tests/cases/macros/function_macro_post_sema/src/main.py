# A deferred (post-sema) function macro reads an argument's inferred int32 type
# (unavailable at expansion) and rewrites sentinel(a, b) -> a + b. combine(3, 4) -> 7.
# drop_walrus: a deferred callback that REMOVES a binding (a walrus replaced by
# its value) is accepted.
# late_del: a deferred callback that ADDS a `del` is accepted.
from sentinelmod import drop_walrus, late_del, resolve_sentinel
from tpy import int32


def sentinel(a: int32, b: int32) -> int32:
    return 0


@resolve_sentinel
def combine(a: int32, b: int32) -> int32:
    return sentinel(a, b)


@drop_walrus
def drop() -> None:
    x = 0
    # The deferred callback replaces this walrus by its value.
    print("drop_walrus:", (x := 7))  # tpyc: ok


@late_del
def deleted() -> None:
    # The deferred callback appends `del x` after the print.
    x = 5
    print("late_del:", x)


def main() -> None:
    print(combine(3, 4))
    drop()
    deleted()


main()
