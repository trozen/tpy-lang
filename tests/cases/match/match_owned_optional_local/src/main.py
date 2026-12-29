# A `match` on a local holding an `Own[A] | None` result takes its class arm,
# and a binding in the arm refers to the object the local holds.
from tpy import int32

import part_forms
import part_move
import part_patterns
import part_positions
from fixtures import A, find


# class arm, then a wildcard
def class_wildcard(k: int32) -> None:
    m = find(k)
    match m:
        case A():  # tpyc: ok
            print("class_wildcard", m.n)
        case _:
            print("class_wildcard other")


# None arm last, no wildcard
def none_last(k: int32) -> None:
    m = find(k)
    match m:  # tpyc: ok
        case A():
            print("none_last", m.n)
        case None:
            print("none_last none")


# None arm first; the wildcard after it holds the object
def none_first(k: int32) -> None:
    m = find(k)
    match m:
        case None:
            print("none_first none")
        case _:
            print("none_first", m.n)  # tpyc: ok


# both sides return, so no return is missing after the match
def exhaustive_return(k: int32) -> int32:
    m = find(k)
    match m:  # tpyc: ok
        case A():
            return m.n
        case None:
            return -1


# the same with the None arm first
def return_none_first(k: int32) -> int32:
    m = find(k)
    match m:  # tpyc: ok
        case None:
            return -1
        case A():
            return m.n


# the class arm alone does not take None, and the warning says so
def class_only(k: int32) -> None:
    m = find(k)
    match m:  # tpyc: warning(/non-exhaustive match on 'Own\[A\] \| None'; missing: None /)
        case A():
            print("class_only", m.n)


# a field capture and a field value
def fields(k: int32) -> None:
    m = find(k)
    match m:
        case A(n=2):  # tpyc: ok
            print("fields two")
        case A(n=v):  # tpyc: ok
            print("fields", v)
        case _:
            print("fields other")


# `as` binds the local's object: a write through either name shows in both
def as_alias(k: int32) -> None:
    m = find(k)
    match m:
        case A() as x:  # tpyc: ok
            x.n = 50
            print("as_alias", m.n)
            m.bump()
            print("as_alias", x.n)
        case _:
            print("as_alias other")
    if m is not None:
        print("as_alias after", m.n)


# a bare capture after the None arm binds the object the same way
def bare_capture(k: int32) -> None:
    m = find(k)
    match m:
        case None:
            print("bare_capture none")
        case x:  # tpyc: ok
            x.n = 60
            print("bare_capture", m.n)


# a captured reference-type field is the object's field, not a copy
def field_alias(k: int32) -> None:
    m = find(k)
    match m:
        case A(inn=i):  # tpyc: ok
            i.v = 70
            print("field_alias", m.inn.v)
        case _:
            print("field_alias other")


def main() -> None:
    for k in [0, 1, 2]:
        class_wildcard(k)
        none_last(k)
        none_first(k)
        print("exhaustive_return", exhaustive_return(k))
        print("return_none_first", return_none_first(k))
        class_only(k)
        fields(k)
        as_alias(k)
        bare_capture(k)
        field_alias(k)
    part_patterns.main()
    part_forms.main()
    part_positions.main()
    part_move.main()


main()
