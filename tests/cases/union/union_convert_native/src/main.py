# A union whose alternative is a native type spelled as a C++ pointer, one
# overloading operator&, one whose namespace deletes operator& for every
# variant, or a @nomove one that cannot move, converts between its forms as
# any other union; a buffer-holding value member returned copies as its
# scalar twin does; an owning last-use argument copies (part_last_use).
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import int32, Own, ValueType, copy, nomove
from tpy.extern import native
import part_last_use


@native("::Handle")
class H(ValueType):
    pass


@native("::handle_value")
def handle_value(h: H) -> int32: ...


@native("::Amp")
class Amp(ValueType):
    def __init__(self, v: int32) -> None: ...


@native("::amp_value")
def amp_value(a: Amp) -> int32: ...


@nomove
@native("::PinnedValue")
class P(ValueType):
    def __init__(self) -> None: ...


@nomove
@native("::Stuck")
class S:
    v: int32
    def __init__(self) -> None: ...


@native("::Tally")
class Tally(ValueType):
    def __init__(self, n: int32) -> None: ...


@native("::tally_value")
def tally_value(t: Tally) -> int32: ...


@native("::take_tally_copies")
def take_tally_copies() -> int32: ...


@native("sdk::Item")
class Item(ValueType):
    def __init__(self, n: int32) -> None: ...


@native("::item_value")
def item_value(i: Item) -> int32: ...


class A:
    def __init__(self, v: int32) -> None:
        self.v = v


def show(u: A | H) -> int32:
    if isinstance(u, A):
        return u.v
    return handle_value(u)


def bump(u: A | H) -> None:
    if isinstance(u, A):
        u.v += 1


def show_amp(u: A | Amp) -> int32:
    if isinstance(u, A):
        return u.v
    return amp_value(u)


def append_pinned(xs: list[A | P], t: A | P) -> None:
    a = copy(t)
    # The owned local's last use: the whole union is copied in, as on
    # master (part_last_use).
    xs.append(a)


def append_stuck(xs: list[A | S], t: A | S) -> None:
    a = copy(t)
    # Copied in whole at the last use, as on master (part_last_use).
    xs.append(a)


@nomove
@native("::Latch")
class L:
    v: int32
    def __init__(self) -> None: ...


def append_all_stuck(xs: list[S | L], t: S | L) -> None:
    a = copy(t)
    # Every alternative cannot move: copied in whole, as on master.
    xs.append(a)


class Twice:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __copy__(self) -> Own[Twice]:
        # Every copy doubles the value, so the output counts copies.
        return Twice(self.n * 2)


def twice_n(u: Twice | P) -> int32:
    if isinstance(u, Twice):
        return u.n
    return 0


def append_twice(xs: list[Twice | P], t: Twice | P) -> None:
    u = copy(t)
    # Copied in whole at the last use, as on master, and copied again by the
    # append, since P's deleted move leaves the union no move constructor
    # (part_last_use's TODO entry): two __copy__ calls past copy()'s.
    xs.append(u)


def append_twice_scalar(xs: list[Twice], t: Twice) -> None:
    v = copy(t)
    xs.append(v)  # the scalar twin moves in


def lit_stuck(t: A | S) -> Own[list[A | S]]:
    a = copy(t)
    # The owned local's last use in a literal moves A and copies the @nomove
    # native S (BUGS.md#union-nonmovable-member-silent-copy); master failed
    # g++ here. The copy reads S as an lvalue where master's move passed an
    # rvalue (BUGS.md#union-nomove-fallback-copies-lvalue).
    return [a]


def ret_tally(t: A | Tally) -> Own[A | Tally]:
    u = copy(t)
    return u  # the owned local's last use: the buffer moves out


def ret_tally_scalar(t: Tally) -> Own[Tally]:
    v = copy(t)
    return v


def tally_of(u: A | Tally) -> int32:
    if isinstance(u, A):
        return u.v
    return tally_value(u)


def show_item(u: A | Item) -> int32:
    if isinstance(u, A):
        return u.v
    return item_value(u)


def main() -> None:
    u: A | H = A(4)
    bump(u)
    print("native_alias", show(u))  # the pointer-valued alternative's read borrow
    xs: list[A | Amp] = [Amp(7)]
    # The element's borrow takes the address through std::addressof, never
    # the native type's own operator& (BUGS.md#identity-native-operator-addressof).
    print("native_addressof", show_amp(xs[0]))
    ps: list[A | P] = []
    append_pinned(ps, A(5))
    append_pinned(ps, P())  # the member that cannot move is the active one
    print("native_pinned", len(ps))
    ss: list[A | S] = []
    append_stuck(ss, S())
    append_stuck(ss, A(1))
    print("native_stuck", len(ss))
    ls: list[S | L] = []
    append_all_stuck(ls, S())
    append_all_stuck(ls, L())
    print("native_all_stuck", len(ls))
    print("native_lit_stuck", len(lit_stuck(S())), len(lit_stuck(A(2))))
    tw: list[Twice | P] = []
    append_twice(tw, Twice(3))
    tws: list[Twice] = []
    append_twice_scalar(tws, Twice(3))
    print("native_twice", twice_n(tw[0]), tws[0].n)
    take_tally_copies()
    # The union return copies as often as its scalar twin: once, at copy().
    r = tally_of(ret_tally(Tally(3)))
    n = take_tally_copies()
    s = tally_value(ret_tally_scalar(Tally(3)))
    print("native_tally", r, n, s, take_tally_copies())
    its: list[A | Item] = [A(2), Item(3)]
    # The element's borrow is taken through std::addressof, never the
    # operator& the native type's namespace deletes, nor that namespace's
    # own `uc_value`.
    print("native_adl", show_item(its[0]), show_item(its[1]))
    part_last_use.main()


main()
