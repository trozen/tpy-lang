# A mixed tuple LOCAL or parameter (a readonly leaf beside an owned one)
# handed on whole converts element by element: the readonly leaf is copied
# (warned), the owned one moves -- in a nested element too, leaf by leaf.
from tpy import Own, int32, readonly

from fixtures import A, N


def mkt() -> Own[tuple[readonly[A], N]]:
    return (A(5), N(6))


# returned whole, as the parameter is.
def local_return() -> tuple[Own[A], Own[N]]:
    t = mkt()
    return t  # tpyc: warning(/copies A into owned storage \(tuple element 0\)/)


KEEPRO: list[tuple[readonly[A], N]] = []


# stored whole into readonly storage.
def local_store() -> None:
    t = mkt()
    KEEPRO.append(t)  # tpyc: warning(/copies A into owned storage \(tuple element 0\)/)


def mkm() -> tuple[tuple[Own[readonly[A]], Own[A]], int32]:
    return ((A(1), A(2)), 3)


# nested: leaf 0.0 is copied, leaf 0.1 moves, element 1 is a value.
def nested_mixed() -> tuple[tuple[Own[A], Own[A]], int32]:
    t = mkm()
    return t  # tpyc: warning(/copies A into owned storage \(tuple element 0\.0\)/)


def mkv() -> tuple[tuple[Own[A], Own[A]], int32]:
    return ((A(11), A(12)), 13)


# the nested twin with every leaf owned mutable: one whole move.
def nested_moves() -> tuple[tuple[Own[A], Own[A]], int32]:
    t = mkv()
    return t  # tpyc: ok


def mkr() -> tuple[tuple[Own[readonly[A]], Own[readonly[A]]], int32]:
    return ((A(21), A(22)), 23)


# the nested twin with every leaf readonly: both copied.
def nested_copies() -> tuple[tuple[Own[A], Own[A]], int32]:
    t = mkr()
    return t  # tpyc: warning(/copies A into owned storage \(tuple element 0\.0\)/) warning(/copies A into owned storage \(tuple element 0\.1\)/)


def take_whole(t: Own[tuple[A, N]]) -> int32:
    t[0].v += 1
    t[1].n += 1
    return t[0].v + t[1].n


def take_elems(t: tuple[Own[A], Own[N]]) -> int32:
    t[0].v += 1
    t[1].n += 1
    return t[0].v + t[1].n


# a mixed parameter at an owning tuple slot, spelled either way: the
# readonly leaf is copied (warned), the owned one moves.
def param_whole(t: tuple[Own[readonly[A]], Own[N]]) -> int32:
    return take_whole(t)  # tpyc: warning(/copies A into owned storage \(tuple element 0\)/)


def param_elems(t: tuple[Own[readonly[A]], Own[N]]) -> int32:
    return take_elems(t)  # tpyc: warning(/copies A into owned storage \(tuple element 0\)/)


def main() -> None:
    lr = local_return()
    lr[0].v += 1
    print("mixed local return", lr[0].v, lr[1].n)
    local_store()
    print("mixed local store", KEEPRO[0][0].v, KEEPRO[0][1].n)
    # each result is the caller's own: a write through it shows on re-read.
    r = nested_mixed()
    a0 = r[0][0]
    a0.v += 5
    print("mixed nested", r[1], a0.v, r[0][0].v, r[0][1].v)
    m = nested_moves()
    m0 = m[0][0]
    m0.v += 5
    print("mixed nested moves", m[1], m0.v, m[0][0].v, m[0][1].v)
    c = nested_copies()
    c0 = c[0][0]
    c0.v += 5
    print("mixed nested copies", c[1], c0.v, c[0][0].v, c[0][1].v)
    print("mixed param whole", param_whole((A(31), N(32))))
    print("mixed param elems", param_elems((A(33), N(34))))
