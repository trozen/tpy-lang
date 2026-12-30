# Method and parameter shapes: static, class, consuming and inherited
# methods, every parameter kind, properties beside methods.
from typing import Self, TypedDict, Unpack, overload
from tpy import Own, dispatch, int32, readonly

from signature_mac import check_versions


class Opts(TypedDict):
    w: int32


class Item:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Shapes:
    n: int32

    def __init__(self) -> None:
        self.n = 7

    @dispatch
    def pick(self, k: int32) -> int32:
        return k

    @dispatch
    def pick(self, k: str) -> str:
        return k

    # The stubs are the versions, not the implementation under them.
    @overload
    def stubbed(self, k: int32) -> int32: ...
    @overload
    def stubbed(self, k: str) -> int32: ...

    def stubbed(self, k: int32 | str) -> int32:
        return 8

    @dispatch
    def take(self) -> int32:
        return self.n

    @dispatch
    def take(self: Own[Self]) -> str:
        return "taken"

    @staticmethod
    def stat(a: int32) -> int32:
        return a

    @classmethod
    def made(cls, a: int32) -> int32:
        return a + 1

    def kinds(self, a: Item, /, b: int32, *, c: int32, d: int32 = 1) -> int32:
        return a.n + b + c + d

    def star(self, *xs: int32) -> int32:
        return len(xs)

    def options(self, **o: Unpack[Opts]) -> int32:
        return o["w"]

    @readonly
    def whole(self, k: Item) -> int32:
        return k.n

    def only_self(self: readonly[Self], k: Item) -> int32:
        k.n += 1
        return k.n


class Base[T]:
    v: T

    def __init__(self, v: Own[T], w: int32 = 3) -> None:
        self.v = v

    def echo(self, a: T) -> T:
        return a

    def keyed[U](self, u: U) -> Own[dict[U, list[T]]]:
        return {}

    def data(self) -> int32:
        return 1

    @property
    def size(self) -> int32:
        return 2


class Sub(Base[str]):
    @property
    def data(self) -> str:
        return "property"

    def size(self) -> int32:
        return 3


@check_versions
def variants(v: Shapes) -> None:
    print("variants", v.pick(1), v.pick("a"), v.stubbed("a"), v.take())


@check_versions
def receivers(v: Shapes) -> None:
    print("receivers", v.stat(1), v.made(1))


@check_versions
def parameters(v: Shapes) -> None:
    print("parameters", v.kinds(Item(1), 2, c=3), v.star(1, 2), v.options(w=4))


@check_versions
def readonly_spellings(v: Shapes) -> None:
    print("readonly_spellings", v.whole(Item(1)), v.only_self(Item(1)))


@check_versions
def inherited(s: Sub) -> None:
    print("inherited", s.echo("a"), len(s.keyed(1)), s.data, s.size())


def main() -> None:
    v = Shapes()
    variants(v)
    receivers(v)
    parameters(v)
    readonly_spellings(v)
    inherited(Sub("v"))
