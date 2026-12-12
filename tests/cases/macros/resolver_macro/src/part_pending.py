# Operands whose type is still being inferred are read without deciding it:
# a list local, a list later widened, a number inside an overloaded call's
# argument (analyzed per candidate), two numbers settling at different
# times. The selection is checked again once each settles.
from tpy import dispatch, int64
from rq import q_ext, q_inc, q_listed, q_rows, q_two


def inc_int(x: int) -> int:
    return x + 1


def two(a: int, b: int64) -> int:
    return a + b


@dispatch
def over(x: int) -> int:
    return x


@dispatch
def over(x: str) -> int:
    return len(x)


def big() -> int:
    return 2 ** 40


def count_ints(xs: list[int]) -> int:
    return len(xs)


def row_count[T](d: T) -> int:
    return 17


def main() -> None:
    ys = [1, 2]
    q_ext(ys, 3)  # tpyc: ok
    print("pending list", ys)
    zs = [1, 2]
    q_ext(zs, 3)  # tpyc: ok
    zs.append(int64(5))
    print("pending list widened", zs)
    # an empty list filled later: re-checked once it settles, shown as the
    # list it settled to
    es = []
    es.append(1)
    print("pending container rechecked", q_listed(es))  # tpyc: ok
    j = 0
    # inside an overloaded call's argument
    print("pending under overload", over(q_inc(j)))  # tpyc: ok
    a = 1
    b = 2
    print("two pending", q_two(a, b))  # tpyc: ok
    a = big()
    b = int64(3)
    print("two settled", a > b)
    # a list literal inside a dict literal settles after the dict: the
    # selection is checked once the whole operand has
    d = {1: [1, 2]}
    print("pending nested", q_rows(d))  # tpyc: ok
    d[1].append(3)
    print("pending nested after", d)
