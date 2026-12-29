# Guards, or-patterns and subclass arms over an owned Optional local.
from tpy import Own, int32

from fixtures import A, Kid, find, find_kid


# a guard reads the arm's capture; when it fails, the later class arm runs
def guarded(k: int32) -> None:
    m = find(k)
    match m:
        case A(n=v) if v > 5:  # tpyc: ok
            print("guarded big", v)
        case A() as x:  # tpyc: ok
            x.n += 10
            print("guarded small", m.n)
        case None:
            print("guarded none")


def or_values(k: int32) -> None:
    m = find(k)
    match m:
        case A(n=1) | A(n=2):  # tpyc: ok
            print("or_values", m.n)
        case A():
            print("or_values rest", m.n)
        case None:
            print("or_values none")


# the first arm takes the object and None alike
def or_none(k: int32) -> None:
    m = find(k)
    match m:
        case A() | None:  # tpyc: ok
            print("or_none", m is None)


# None is gone after the or-group, so the last arm reads the object
def or_none_then_class(m: Own[A] | None) -> None:
    match m:
        case A(n=1) | None:
            print("or_none_then_class first")
        case A():
            print("or_none_then_class", m.n)  # tpyc: ok


# the wildcard alternative reads the object only because None went earlier
def none_then_or_wildcard(k: int32) -> None:
    m = find(k)
    match m:
        case None:
            print("none_then_or_wildcard none")
        case A(n=1) | _:
            print("none_then_or_wildcard", m.n)  # tpyc: ok


def or_none_then_or_wildcard(m: Own[A] | None) -> None:
    match m:
        case A(n=1) | None:
            print("or_none_then_or_wildcard first")
        case A(n=2) | _:
            print("or_none_then_or_wildcard", m.n)  # tpyc: ok


# a plain `A | None` subject: the arm can hold None, so the read is checked
def or_none_borrowed(m: A | None) -> None:
    match m:
        case A() | None:
            try:
                n = m.n  # tpyc: warning(/Potential None access/)
                print("or_none_borrowed", n)
            except Exception:
                print("or_none_borrowed absent")


# the wildcard alternative takes None too
def or_wildcard_borrowed(m: A | None) -> None:
    match m:
        case A(n=1) | _:
            try:
                n = m.n  # tpyc: warning(/Potential None access/)
                print("or_wildcard_borrowed", n)
            except Exception:
                print("or_wildcard_borrowed absent")


# an owned `A` is never a `Kid`: the class arm after the subclass arm runs
def subclass_first(k: int32) -> None:
    m = find(k)
    match m:
        case Kid():  # tpyc: warning(/class pattern 'Kid' on 'A' never matches/)
            print("subclass_first kid")
        case A():  # tpyc: ok
            print("subclass_first", m.n)
        case _:
            print("subclass_first other")


# an owned `Kid`: its own arm by field value, else the base class arm
def subclass_owned(k: int32) -> None:
    m = find_kid(k)
    match m:
        case Kid(z=2):  # tpyc: ok
            print("subclass_owned two")
        case A() as x:  # tpyc: ok
            x.n = 30
            print("subclass_owned", m.n, m.z)
        case _:
            print("subclass_owned other")


def main() -> None:
    for k in [0, 1, 2, 7]:
        guarded(k)
        or_values(k)
        or_none(k)
        or_none_then_class(find(k))
        none_then_or_wildcard(k)
        or_none_then_or_wildcard(find(k))
        subclass_first(k)
        subclass_owned(k)
    or_none_borrowed(None)
    or_none_borrowed(A(4))
    or_wildcard_borrowed(None)
    or_wildcard_borrowed(A(1))
