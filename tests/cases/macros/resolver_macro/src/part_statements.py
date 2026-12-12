# Resolver sites in a method, a constructor, a try/finally and a match arm.
from rq import q_inc


def inc_int(x: int) -> int:
    return x + 1


class Acc:
    n: int

    def __init__(self, n: int) -> None:
        # constructor
        self.n = q_inc(n)  # tpyc: ok

    def bump(self) -> int:
        # method
        self.n = q_inc(self.n)  # tpyc: ok
        return self.n


def guarded(n: int) -> int:
    try:
        # try body, with a finally
        return q_inc(n)  # tpyc: ok
    finally:
        print("statements finally", q_inc(n))  # tpyc: ok


def arm(n: int) -> int:
    match n:
        case 0:
            # match arm
            return q_inc(n)  # tpyc: ok
        case _:
            return n


def main() -> None:
    a = Acc(1)
    n = a.n
    print("statements ctor", n, a.bump())
    g = guarded(3)
    print("statements try", g)
    print("statements match", arm(0), arm(5))
