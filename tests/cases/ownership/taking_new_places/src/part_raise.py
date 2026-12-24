# `raise e` of an exception nothing else reaches afterwards.
from tpy import Own, copy, int32

from fixtures import E


def last_use() -> None:
    e = E(1)
    e.n = 2
    raise e  # tpyc: ok copy_gap(last-use-lent-to-callee-copies, extra, TpyRaise.raise_expr)


def fresh() -> None:
    raise E(3)  # tpyc: ok


def owned(e: Own[E]) -> None:
    raise e  # tpyc: ok copy_gap(last-use-lent-to-callee-copies, extra, TpyRaise.raise_expr)


def copied(e: E) -> None:
    f = copy(e)
    f.n += 1
    raise f  # tpyc: ok copy_gap(last-use-lent-to-callee-copies, extra, TpyRaise.raise_expr)


def again() -> None:
    try:
        raise E(5)
    except E as e:
        e.n += 1
        raise e  # tpyc: ok copy_gap(last-use-lent-to-callee-copies, extra, TpyRaise.raise_expr)


def message() -> None:
    raise ValueError("m")  # tpyc: ok


def main() -> None:
    held = E(7)
    for k in range(6):
        try:
            if k == 0:
                last_use()
            elif k == 1:
                fresh()
            elif k == 2:
                owned(E(4))
            elif k == 3:
                copied(held)
            elif k == 4:
                again()
            else:
                message()
        except E as e:
            print("raise", k, e.n)
        except ValueError:
            print("raise", k, "value")
    print("raise held", held.n)
