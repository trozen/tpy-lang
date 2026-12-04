# Macro-built rebindings (`r_*`, see bindmacros) inside compound statements.
from bindmacros import to_assign
from fixtures import Rec, opt
from tpy import int32


@to_assign
def if_body(n: int32) -> None:
    # In an `if` body.
    r_b = opt(n)
    if n > 1:
        r_b = None  # tpyc: ok
    print("if_body:", r_b)


@to_assign
def for_body() -> None:
    # In a `for` body: the list bound before the loop keeps its alias.
    r_l: list[int32] = [9]
    first = r_l
    for i in range(3):
        r_l = [i]  # tpyc: ok
    first.append(1)
    print("for_body:", r_l, first)


@to_assign
def while_body() -> None:
    # In a `while` body.
    r_o: Rec | None = Rec(1)
    k = 0
    while k < 2:
        r_o = None  # tpyc: ok
        k += 1
    print("while_body:", r_o is None)


@to_assign
def try_finally() -> None:
    # In a `try` body and its `finally`.
    r_s = opt(4)
    try:
        r_s = None  # tpyc: ok
    finally:
        r_s = opt(8)  # tpyc: ok
    print("try_finally:", r_s)


@to_assign
def match_arm(n: int32) -> None:
    # In a `match` arm.
    r_m = opt(n)
    match n:
        case 1:
            r_m = None  # tpyc: ok
        case _:
            r_m = opt(n + 10)  # tpyc: ok
    print("match_arm:", r_m)


def main() -> None:
    if_body(1)
    if_body(2)
    for_body()
    while_body()
    try_finally()
    match_arm(1)
    match_arm(2)
