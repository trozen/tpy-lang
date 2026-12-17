# Readonly Optional holders: returns of a narrowed and an unnarrowed one,
# an `Own[readonly[A]] | None` parameter at an owning Optional slot, and
# a named `Own[readonly[A] | None]` result, present and absent.
from tpy import Own, int32, readonly

from fixtures import A, mko, show, take


class B:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


# a narrowed readonly Optional returned at `-> Own[A]`: a copy of the payload.
def return_ro_opt() -> Own[A]:
    o: readonly[A] | None = A(22)
    if o is not None:
        return o  # tpyc: warning(/copies A into owned storage/)
    return A(0)


# a narrowed mutable Optional returned at `-> Own[A]`: the payload moves.
def return_mut_opt() -> Own[A]:
    o: A | None = A(23)
    if o is not None:
        return o  # tpyc: ok
    return A(0)


# unnarrowed: the Optional and the union are copied whole.
def return_unnarrowed(c: bool) -> Own[A | None]:
    o: readonly[A] | None = None
    if c:
        o = A(24)
    return o  # tpyc: warning(/copies A \| None into owned storage/)


def return_union(c: bool) -> Own[A | B]:
    u: readonly[A | B] = A(25)
    if c:
        u = B(26)
    return u  # tpyc: warning(/copies A \| B into owned storage/)


def takeo(x: Own[A] | None) -> int32:
    return x.v if x is not None else -1


# an `Own[readonly[A]] | None` parameter copies into an owning Optional
# slot, as the scalar `Own[readonly[A]]` does into `Own[A]`.
def param_opt(a: Own[readonly[A]] | None) -> int32:
    return takeo(a)  # tpyc: warning(/copies A \| None into owned storage/)


def param_opt_return(a: Own[readonly[A]] | None) -> Own[readonly[A]] | None:
    return a  # tpyc: warning(/copies A \| None into owned storage/)


# a named `Own[readonly[A] | None]` result reaches an owning Optional slot
# as a copy, present or absent, and its None test is its own.
def named_opt(c: bool) -> int32:
    r = mko(31, c)
    return takeo(r)  # tpyc: warning(/copies A \| None into owned storage/)


def named_opt_return(c: bool) -> Own[A | None]:
    r = mko(32, c)
    return r  # tpyc: warning(/copies A \| None into owned storage/)


def named_opt_test(c: bool) -> None:
    q = mko(33, c)
    if q is not None:
        show("named opt test", q)
    else:
        print("named opt test none")


# the absent result, read through a parameter.
def absent(q: readonly[A] | None) -> None:
    if q is not None:
        print("absent take", take(q))  # tpyc: warning(/copies A into owned storage/)
    else:
        print("absent none")


def main() -> None:
    show("return ro opt", return_ro_opt())
    show("return mut opt", return_mut_opt())
    r1 = return_unnarrowed(True)
    r2 = return_unnarrowed(False)
    print("return unnarrowed", r1 is not None, r2 is None)
    u = return_union(False)
    print("return union", isinstance(u, A))
    print("param opt", param_opt(A(27)), param_opt(None))
    r = param_opt_return(A(28))
    print("param opt return", r is not None)
    absent(mko(29, False))
    absent(mko(30, True))
    print("named opt", named_opt(True), named_opt(False))
    a = named_opt_return(True)
    b = named_opt_return(False)
    print("named opt return", a is not None, b is None)
    named_opt_test(True)
    named_opt_test(False)
