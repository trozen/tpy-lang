# `-> str` slots filled further down the class tree, and slots that spell
# their `str` as `readonly[str]` or a `Literal`.
from typing import Literal, Protocol
from tpy import String, dynamic, readonly
from fixtures import churn


@dynamic
class Named(Protocol):
    def name(self) -> str: ...


class Base(Named):
    _name: str

    def __init__(self, n: str) -> None:
        self._name = n

    def name(self) -> str:
        return "base " + self._name


class Mid(Base):
    pass


# `-> str` again, two classes below the protocol.
class LeafStr(Mid):
    def name(self) -> str:
        # The slot refuses `-> StrView` this far down too.
        return self._name  # tpyc: warning(/'self._name'; use -> String to silence/)


# `-> String` over a `-> str` override.
class LeafString(Mid):
    def name(self) -> String:
        return self._name


@dynamic
class Source[T](Protocol):
    def get(self) -> T: ...


class Field(Source[str]):
    _name: str

    def __init__(self, n: str) -> None:
        self._name = n

    def get(self) -> str:
        # A `-> T` slot at `str` refuses `-> StrView` as a `-> str` one does.
        return self._name  # tpyc: warning(/'self._name'; use -> String to silence/)


@dynamic
class ReadName(Protocol):
    def name(self) -> readonly[str]: ...


class ReadBase(ReadName):
    _name: str

    def __init__(self, n: str) -> None:
        self._name = n

    def name(self) -> readonly[str]:
        # a `readonly[str]` slot returns an owned `str` too: no view to offer
        return self._name  # tpyc: warning(/use -> String to silence/)


# `-> String` at a `-> readonly[str]` slot.
class ReadLeaf(ReadBase):
    def name(self) -> String:
        return self._name


@dynamic
class Fixed(Protocol):
    def name(self) -> Literal["a literal long enough to live on the heap"]: ...


# `-> String` at a `Literal` slot.
class FixedName(Fixed):
    def name(self) -> String:
        return "a literal long enough to live on the heap"


def through_named(tag: str, n: Named) -> None:
    name = n.name()
    churn()
    print(tag, "slot:", name)


def test_subclass_again() -> None:
    leaf = LeafStr("leaf str " + "l" * 40)
    name = leaf.name()
    churn()
    print("again str direct:", name)
    through_named("again str", leaf)
    leaf_string = LeafString("leaf string " + "s" * 40)
    owned = leaf_string.name()
    churn()
    print("again string direct:", owned)
    through_named("again string", leaf_string)


def test_generic_field() -> None:
    got = Field("generic field " + "f" * 40).get()
    churn()
    print("generic field:", got)


def test_readonly_slot() -> None:
    leaf = ReadLeaf("readonly " + "r" * 40)
    name = leaf.name()
    churn()
    print("readonly:", name)


def test_literal_slot() -> None:
    name = FixedName().name()
    churn()
    print("literal:", name)


def main() -> None:
    test_subclass_again()
    test_generic_field()
    test_readonly_slot()
    test_literal_slot()
