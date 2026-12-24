# Receivers that are not user classes, and the questions with no answer.
from builtins import dict as Mapping
from tpy import Ptr, auto_readonly, dispatch, int32, readonly, take_ptr

from fixtures import Box
from member_mac import check_members


# Built-in receivers answer too.
@check_members
def builtins(xs: list[int32], d: dict[str, int32], p: Ptr[int32]) -> int32:
    return xs[0] + d["a"]


# A built-in generic named bare answers in its own parameters.
@check_members
def bare_builtin() -> int32:
    return len(Mapping[str, int32]())


# A readonly receiver and an unknown member have no answer.
@check_members
def unanswered(r: readonly[Box[int32]], b: Box[int32]) -> int32:
    return b.first()


class Item:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Versions:
    item: Item

    def __init__(self) -> None:
        self.item = Item(1)

    @dispatch
    def same(self, a: int32) -> int32:
        return a

    @dispatch
    def same(self, a: str) -> int32:
        return len(a)

    @dispatch
    def differ(self, a: int32) -> int32:
        return a

    @dispatch
    def differ(self, a: str) -> str:
        return a

    @dispatch
    def access(self, a: int32) -> Item:
        return self.item

    @dispatch
    def access(self, a: str) -> readonly[Item]:
        return self.item

    # The readonly half first: a mutable receiver still runs the other.
    @dispatch
    @readonly
    def pair(self) -> readonly[Item]:
        return self.item

    @dispatch
    def pair(self) -> Item:
        return self.item

    @auto_readonly
    def accessor(self) -> Item:
        return self.item


# Several versions answer only when each one a call can run returns one type.
@check_members
def versions(v: Versions) -> int32:
    v.pair().n += 1
    v.accessor().n += 1
    return v.same("ab") + v.item.n


def main() -> None:
    xs = [1]
    print("builtins", builtins(xs, {"a": 2}, take_ptr(xs[0])))
    print("bare_builtin", bare_builtin())
    print("versions", versions(Versions()))
    b = Box(1, 6)
    print("unanswered", unanswered(b, b))
