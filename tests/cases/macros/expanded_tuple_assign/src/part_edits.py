# Macro edits to a tuple assign after the fact: a repeated unpack, a helper
# whose targets are generated names, and a type declared before a later
# macro replaced the literal or moved or removed its target.
from tpy import int32, int64
from tuplemac import (annotate_first, annotate_last, fresh_tuple_target,
                      keep_first_target, repeat_unpack, retarget_second_unpack,
                      reverse_unpack, swap_helper, unpack_from_call)


# A body holding the written swap twice, the copy retargeted to two other
# locals of another type: each copy gets its own temps.
@retarget_second_unpack(a="x", b="y")
@repeat_unpack
def repeated() -> int32:
    a = [1]
    b = [2]
    x = 10
    y = 20
    a, b = b, a  # tpyc: ok
    a.append(5)
    return a[0] * 1000 + b[0] * 100 + len(a) * 10 + x // 10


def pair() -> tuple[int32, int32]:
    return 3, 4


# The first target is given `int32`, then the literal becomes `pair()`: the
# target keeps the declared type, as `x: int32` written before the unpack.
@unpack_from_call(callee="pair")
@annotate_first
def annotated_call() -> int32:
    x, y = 1, 2  # tpyc: ok
    return x * 10 + y


def str_int() -> tuple[str, int32]:
    return "yes", 1


# `y` is given `str`, then the targets swap and the literal becomes
# `str_int()`: the type follows `y` to its new position.
@reverse_unpack(callee="str_int")
@annotate_last
def moved_call() -> str:
    x, y = 1, "no"  # tpyc: ok
    return y


# `y` is given `int64`, then targets and literal reverse together: `y`
# still binds 3000000000, which only its `int64` holds.
@reverse_unpack
@annotate_last
def moved_literal() -> int64:
    x, y = 1, 3000000000  # tpyc: ok
    return y + x


def one() -> tuple[int32]:
    return (5,)


# `y` is given `int32`, then removed: the type has no binding left.
@keep_first_target(callee="one")
@annotate_last
def removed() -> int32:
    x, y = 1, 2  # tpyc: ok
    return x


# A target named twice: the declared type lands on its first binding,
# as `x: int64` written ahead of `x, x = 3000000000, 2` (prints 2).
@annotate_first
def twice() -> int64:
    x, x = 3000000000, 2  # tpyc: ok
    return x


# A generated tuple target the same macro typed (prints 3000000001).
@fresh_tuple_target
def fresh_target() -> int64:  # tpyc: ok
    return 0


def main() -> None:
    print("repeated", repeated())
    # A call macro's helper swaps its generated-name parameters.
    print("fresh_names", swap_helper(1, 2))
    print("annotated_call", annotated_call())
    print("moved_call", moved_call())
    print("moved_literal", moved_literal())
    print("removed", removed())
    print("twice", twice())
    print("fresh_target", fresh_target())
