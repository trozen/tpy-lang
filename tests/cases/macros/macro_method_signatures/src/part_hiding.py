# Names that answer None although an ancestor or an accessor holds a method of
# that name, and pairs and marks no `def` spells.
from dataclasses import dataclass
from typing import Final, Self
from tpy import auto_own, dispatch, int32, readonly

from part_shapes import Base, Item, Sub
from signature_mac import check_versions


# The property hiding `data` is an ancestor's own.
class Leaf(Sub):
    pass


class Hider(Base[str]):
    echo: int32
    keyed: Final[int32] = 17

    def __init__(self) -> None:
        super().__init__("h")
        self.echo = 5


class Nest(Base[str]):
    class echo:
        n: int32

        def __init__(self) -> None:
            self.n = 9


class Redefined(Base[str]):
    @dispatch
    def echo(self, a: str) -> str:
        return a + "!"

    @dispatch
    def echo(self, a: int32) -> int32:
        return a


class Dial:
    n: int32

    def __init__(self) -> None:
        self.n = 1

    @property
    def level(self) -> int32:
        return self.n

    # `turn` is the property's setter, not a method.
    @level.setter
    def turn(self, value: int32) -> None:
        self.n = value


class Holder:
    item: Item

    def __init__(self) -> None:
        self.item = Item(6)

    def give(self: auto_own[Self]) -> auto_own[Item]:
        return self.item


@dataclass(frozen=True)
class Frozen:
    n: int32

    def reads(self) -> int32:
        return self.n

    def __len__(self) -> int32:
        return self.n


@check_versions
def hidden(leaf: Leaf, h: Hider, d: Dial, n: Nest) -> None:
    print("hidden", leaf.data, h.echo, h.keyed, d.level, Nest.echo().n, n.v)


@check_versions
def redefined(r: Redefined) -> None:
    print("redefined", r.echo("a"), r.echo(2))


@check_versions
def generated_marks(h: Holder, f: Frozen) -> None:
    print("generated_marks", h.give().n, f.reads(), len(f))


# These receivers have no answer, whatever the class declares.
@check_versions
def unanswered(r: readonly[Dial], o: Holder | None) -> None:
    print("unanswered", r.level, o is None)


def main() -> None:
    hidden(Leaf("v"), Hider(), Dial(), Nest("n"))
    redefined(Redefined("r"))
    generated_marks(Holder(), Frozen(4))
    unanswered(Dial(), None)
