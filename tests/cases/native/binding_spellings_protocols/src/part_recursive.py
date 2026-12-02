# A protocol whose member returns the protocol at other type arguments
# (`Chain[T]` -> `Chain[list[T]]`) is read conservatively, and terminates
# (no concrete type instantiates it: BUGS.md#polymorphic-protocol-conformance-recursion);
# one returning itself at its own arguments (`SelfChain[T]`) reads; a
# sibling instantiation of a protocol is read on its own, also when one
# walk reaches both: one whose member writes makes its slot written, the
# other's stays read.
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Protocol
from tpy import Own, ValueType, int32, readonly
from tpy.extern import cpp_template


class Chain[T](Protocol):
    @readonly
    def descend(self) -> "Chain[list[T]]": ...


@cpp_template("(static_cast<void>({0}), 1)")
def use(p: Chain[int32]) -> int32: ...


def forward(p: Chain[int32]) -> int32:
    # polymorphic recursion: answered written, the walk stops
    return use(p)  # tpyc: ok


class SelfChain[T](Protocol):
    @readonly
    def again(self) -> "SelfChain[T]": ...


@cpp_template("(static_cast<void>({0}), 2)")
def use_self(p: SelfChain[int32]) -> int32: ...


class ChainNode:
    n: int32

    def __init__(self) -> None:
        self.n = 1

    @readonly
    def again(self) -> "Own[ChainNode]":
        return ChainNode()


def self_chain(c: ChainNode) -> int32:
    # monomorphic recursion: `again` reads, `c` binds const
    return use_self(c)  # tpyc: ok


class Peer[T](Protocol):
    def get(self) -> T: ...


@cpp_template("(static_cast<void>({0}), static_cast<void>({1}), 2)")
def pair(a: Peer[int32], b: Peer[list[int32]]) -> int32: ...


class IntPeer:
    n: int32

    def __init__(self) -> None:
        self.n = 3

    @readonly
    def get(self) -> int32:
        return self.n


class ListPeer:
    xs: list[int32]

    def __init__(self) -> None:
        self.xs = [1]

    def get(self) -> list[int32]:
        self.xs.append(0)
        return self.xs


def siblings(a: IntPeer, b: ListPeer) -> int32:
    # each instantiation answered on its own: `ListPeer.get` writes `b`
    return pair(a, b)  # tpyc: ok


class Both(Protocol):
    @readonly
    def left(self) -> Peer[int32]: ...

    @readonly
    def right(self) -> Peer[list[int32]]: ...


@cpp_template("(static_cast<void>({0}), 3)")
def use_both(p: Both) -> int32: ...


class Pair:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    @readonly
    def left(self) -> Own[IntPeer]:
        return IntPeer()

    @readonly
    def right(self) -> Own[ListPeer]:
        return ListPeer()


def both(p: Pair) -> int32:
    # one walk reaches `Peer[int32]` and `Peer[list[int32]]`: the list one
    # may be written through, so `p` binds mutable
    return use_both(p)  # tpyc: ok


# A same-argument cycle through a generic protocol (`Root` -> `Cell[Head]` ->
# `Head` -> `Cell[int32]`) reads conservatively: BUGS.md#signature-walk-order-dependent.
class Cell[T](Protocol):
    @readonly
    def get(self) -> T: ...
    @readonly
    def link(self) -> "Head": ...


class Head(Protocol):
    @readonly
    def read(self) -> Cell[int32]: ...


class Root(Protocol):
    @readonly
    def prime(self) -> Head: ...
    @readonly
    def later(self) -> Cell[Head]: ...


@cpp_template("int32_t(std::is_const_v<std::remove_reference_t<decltype(({0}))>>)")
def check_root(a: Root) -> int32: ...


def forward_root(a: Root) -> int32:
    # every member reads, yet `a` is passed mutable: the template sees 0
    return check_root(a)  # tpyc: ok


class IntCell(ValueType):
    def __init__(self) -> None:
        pass
    @readonly
    def get(self) -> int32:
        return 1
    @readonly
    def link(self) -> "ConcreteHead":
        return ConcreteHead()


class ConcreteHead(ValueType):
    def __init__(self) -> None:
        pass
    @readonly
    def read(self) -> IntCell:
        return IntCell()


class HeadCell(ValueType):
    def __init__(self) -> None:
        pass
    @readonly
    def get(self) -> ConcreteHead:
        return ConcreteHead()
    @readonly
    def link(self) -> ConcreteHead:
        return ConcreteHead()


class ConcreteRoot:
    @readonly
    def prime(self) -> ConcreteHead:
        return ConcreteHead()
    @readonly
    def later(self) -> HeadCell:
        return HeadCell()


def main() -> None:
    print("recursive: chain", 1)
    c = ChainNode()
    print("recursive: self chain", self_chain(c))
    c.n = 2
    print("recursive: self chain after", c.n)
    pr = Pair()
    print("recursive: both", both(pr))
    pr.n = 4
    print("recursive: both after", pr.n)
    a = IntPeer()
    b = ListPeer()
    print("recursive: siblings", siblings(a, b))
    b.xs.append(2)
    print("recursive: siblings after", len(b.xs))
    print("recursive: cycle through generic", forward_root(ConcreteRoot()))
