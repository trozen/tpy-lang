# isinstance() tests the protocol the name means: same-named protocols are told
# apart, and an import's other name for a protocol is that protocol.
from pkg._a import Held as HeldA, Kind as KindA
from pkg._b import Kind, Kind as Same
from pkg._sub._deep import Held
from tpy import int32


class OnlyA:
    def kind_a(self) -> str:
        return "a"


class OnlyB:
    def kind_b(self) -> str:
        return "b"


class Both:
    def kind_a(self) -> str:
        return "both a"

    def kind_b(self) -> str:
        return "both b"


class Shallow:
    def held(self) -> int32:
        return 1


class Deep:
    def held(self) -> int32:
        return 2

    def deep(self) -> int32:
        return 3


# The parameter's protocol has the name the check is written with.
def named_alike(x: KindA) -> str:
    if isinstance(x, Kind):
        return "is b"
    return "not b"


def renamed(x: Kind) -> str:
    if isinstance(x, KindA):
        return "is a"
    return "not a"


# Both arms call the method of the member the check leaves.
def second_member(x: KindA | Kind) -> str:
    if isinstance(x, Kind):
        return x.kind_b()
    return x.kind_a()


def first_member(x: KindA | Kind) -> str:
    if isinstance(x, KindA):
        return x.kind_a()
    return x.kind_b()


def flipped(x: Kind | KindA) -> str:
    if not isinstance(x, KindA):
        return x.kind_b()
    return x.kind_a()


# One protocol under two names.
def alias(x: Kind) -> str:
    if isinstance(x, Same):
        return x.kind_b()
    return "no"


def alias_back(x: Same) -> str:
    if isinstance(x, Kind):
        return x.kind_b()
    return "no"


def optional(x: KindA | None) -> str:
    if isinstance(x, KindA):
        return x.kind_a()
    return "none"


# Narrowed to a generic protocol that extends one of its own name.
def child(x: HeldA[int32]) -> int32:
    if isinstance(x, Held):
        return x.deep()
    return x.held()


def main() -> None:
    a = OnlyA()
    b = OnlyB()
    both = Both()
    print("isinstance named alike", named_alike(a), named_alike(both))
    print("isinstance renamed", renamed(b), renamed(both))
    print("isinstance second member", second_member(a), second_member(b), second_member(both))
    print("isinstance first member", first_member(a), first_member(b), first_member(both))
    print("isinstance flipped", flipped(a), flipped(b), flipped(both))
    print("isinstance alias", alias(b), alias_back(b))
    print("isinstance optional", optional(a), optional(None))
    print("isinstance child", child(Shallow()), child(Deep()))
