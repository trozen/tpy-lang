# Library members through a readonly receiver: len / repr / hash / deref /
# reversed / span / str of a readonly value, and `max(b, key=k)` lending its winner from a declared `__iter__`.
import re
from tpy import Span, SpanIter, deref, int32, nocopy, readonly, span
from provider import Cell, CellBag, PlainBag


class Matcher:
    pat: re.Pattern

    def __init__(self) -> None:
        self.pat = re.compile("a+")

    # Implicitly readonly: `self.pat` is readonly here.
    def __len__(self) -> int:
        return len(self.pat.findall("aa b aaa"))  # tpyc: ok


class Box:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v

    def __deref__(self) -> int32:
        return self.v


def show(xs: readonly[list[int32]], t: readonly[tuple[int32, str]],
         b: readonly[Box]) -> None:
    print("stdlib", len(xs), repr(xs), hash(t) == hash((1, "a")),
          deref(b))  # tpyc: ok


def key(c: readonly[Cell]) -> int32:
    return c.n


@nocopy
class Token:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class TokenBag:
    xs: list[Token]

    def __init__(self) -> None:
        self.xs = [Token(3), Token(7)]

    @readonly
    def __span__(self) -> Span[readonly[Token]]:
        return self.xs

    @readonly
    def __iter__(self) -> SpanIter[readonly[Token]]:
        return SpanIter(self.__span__())


class ChildTokenBag(TokenBag):
    pass


class OverridingBag(CellBag):  # tpyc: warning(/hides 'CellBag.__iter__'/)
    # Its own plain `__iter__` replaces the declared one it inherits.
    def __iter__(self) -> SpanIter[readonly[Cell]]:
        return SpanIter(self.__span__())


def token_key(t: readonly[Token]) -> int32:
    return t.n


def bag_key(b: PlainBag) -> int32:
    return b.xs[1].n


def winners() -> None:
    b = CellBag()
    # The winner is the bag's cell: the later write shows through it.
    winner = max(b, key=key)
    b.xs[1].n = 9
    print("stdlib max declared", winner.n)
    p = PlainBag()
    # Undeclared `__iter__`: the cursor is not declared to lend, so the
    # winner is a copy, warned with the declaration that keeps the alias.
    copied = max(p, key=key)  # tpyc: warning(/copies Cell into local 'copied'; use copy\(\) to make this explicit, or, if iterating writes nothing of the receiver, declare 'PlainBag.__iter__' @readonly to keep the alias/)
    print("stdlib max plain", copied.n)
    # Two bags compared, neither iterated: the copy is warned without the
    # `__iter__` remedy, which would not keep this alias.
    pair = max(p, PlainBag(), key=bag_key)  # tpyc: warning(/copies PlainBag into local 'pair'; use copy\(\) to make this explicit$/)
    print("stdlib max pair", pair.xs[1].n)
    tokens = TokenBag()
    # A declared `__iter__` lends a non-copyable winner: no copy to refuse.
    best = max(tokens, key=token_key)  # tpyc: ok
    print("stdlib max nocopy", best.n)
    # An inherited declared `__iter__` lends as its own does.
    child = ChildTokenBag()
    inherited = max(child, key=token_key)  # tpyc: ok
    print("stdlib max inherited", inherited.n)
    # An override's own plain `__iter__` does not inherit the lending: the
    # winner is a warned copy (no later write, which CPython would see).
    over = OverridingBag()
    own = max(over, key=key)  # tpyc: warning(/copies Cell into local 'own'; use copy\(\) to make this explicit, or, if iterating writes nothing of the receiver, declare 'OverridingBag.__iter__' @readonly to keep the alias/)
    print("stdlib max override", own.n)


class Row:
    xs: list[int32]

    def __init__(self) -> None:
        self.xs = [4, 5]

    @readonly
    def __span__(self) -> Span[readonly[int32]]:
        return self.xs

    def __str__(self) -> str:
        return f"Row({len(self.xs)})"


# Builtins whose stubs take `readonly[...]` take a readonly argument.
def builtins_ro(xs: readonly[list[int32]], r: readonly[Row]) -> None:
    for x in reversed(xs):  # tpyc: ok
        print("stdlib reversed", x)
    s = span(r)  # tpyc: ok
    print("stdlib span", len(s), s[0])
    # bool(xs) is refused: BUGS.md#readonly-operand-truth-and-operator-rejected.
    print("stdlib str", str(xs), str(r))  # tpyc: ok


def main() -> None:
    print("stdlib len", len(Matcher()))
    show([1, 2], (1, "a"), Box(3))
    winners()
    builtins_ro([1, 2], Row())
