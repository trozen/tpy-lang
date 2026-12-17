# An `Own[readonly[A]]` parameter: it owns its object but never gives it
# away, into mutable storage or storage declared readonly alike.
from typing import Callable

from tpy import Own, int32, readonly

from fixtures import A, keep, show, take


def param_take(a: Own[readonly[A]]) -> None:
    print("param take", take(a))  # tpyc: warning(/copies A into owned storage/)
    show("param after", a)


def param_append(a: Own[readonly[A]], xs: list[A]) -> None:
    xs.append(a)  # tpyc: warning(/copies A into owned storage/)


def param_return(a: Own[readonly[A]]) -> Own[A]:
    return a  # tpyc: warning(/copies A into owned storage/)


# forwarding into `Own[readonly[A]]` copies too.
def param_forward(a: Own[readonly[A]]) -> None:
    keep(a)  # tpyc: warning(/copies A into owned storage/)


def param_closure(a: Own[readonly[A]]) -> Callable[[], int32]:
    def g() -> int32:  # tpyc: warning(/copies 'a' when it is created/)
        show("param closure", a)
        return 0
    return g


def main() -> None:
    param_take(A(30))
    xs: list[A] = []
    param_append(A(31), xs)
    xs[0].v += 1
    show("param append", xs[0])
    r = param_return(A(32))
    r.v += 1
    show("param return", r)
    param_forward(A(33))
    param_closure(A(34))()
