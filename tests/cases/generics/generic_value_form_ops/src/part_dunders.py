# The dunder rules of the compare of two values of one type parameter: a
# missing ordering asks its reflection (all four), a rich comparison keeps
# its own result, `!=` without `__ne__` negates `==`; and two different type
# parameters keep `::tpy::eq`.
from tpy import int32
from fixtures import GeOnly, GtOnly, LeOnly, Scored


def lt[T](a: T, b: T) -> bool:
    return a < b  # tpyc: ok


def le[T](a: T, b: T) -> bool:
    return a <= b  # tpyc: ok


def ge[T](a: T, b: T) -> bool:
    return a >= b  # tpyc: ok


def differ[T](a: T, b: T) -> bool:
    return a != b  # tpyc: ok


# the operator's own result, read as a number
def lt_score[T](a: T, b: T) -> int32:
    return int32(a < b)  # tpyc: ok


# two type parameters: the master render, `::tpy::eq(a, b)`
def two[T, U](a: T, b: U) -> bool:
    return a == b  # tpyc: ok


def main() -> None:
    print("le/ge_only/fn", le(GeOnly(1), GeOnly(2)), le(GeOnly(2), GeOnly(1)))
    print("lt/gt_only/fn", lt(GtOnly(1), GtOnly(2)), lt(GtOnly(2), GtOnly(1)))
    print("ge/le_only/fn", ge(LeOnly(2), LeOnly(1)), ge(LeOnly(1), LeOnly(2)))
    print("lt/int_result/fn", lt_score(Scored(2), Scored(3)))
    print("ne/eq_int_result/fn", differ(Scored(1), Scored(1)))
    print("eq/two_params/fn", two(1, 1), two("a", "b"))
