# A factory default is the call written at each slot it fills: the field's
# `self.f = factory()`, the constructor's explicit argument, a keyword fill;
# under a user-written `__init__` an `Item | None` factory field's factory
# never runs (a record-typed one still default-constructs the record,
# BUGS.md#ctor-demoted-field-default-construct-runs-init).
from dataclasses import dataclass, field
from tpy import int8, int32


@dataclass
class Pt:
    x: int32 = 1


@dataclass
class Narrow:
    # `int32()` narrowed into the optional's int8, checked at run time as
    # the explicit `Narrow(int32())` is.
    v: int8 | None = field(default_factory=int32)  # tpyc: ok
    y: int32 = 0


@dataclass
class Rec:
    # A fresh `Pt` per construction, the object the field then holds.
    p: Pt | None = field(default_factory=Pt)  # tpyc: ok
    y: int32 = 0


@dataclass
class Item:
    x: int32

    def __init__(self) -> None:
        print("factory")
        self.x = 7


@dataclass
class Bag:
    # A user `__init__` assigning a factory field: the factory runs only in
    # a synthesized `__init__`, so the body's own call is the only one.
    v: Item | None = field(default_factory=Item)  # tpyc: ok

    def __init__(self) -> None:
        print("body")
        self.v = Item()


@dataclass
class BagTwin:
    # The same `__init__` over a plain `None` default.
    v: Item | None = None

    def __init__(self) -> None:
        print("body")
        self.v = Item()


@dataclass
class GBag[T]:
    # Generic: the same rule at a field whose type names a type parameter.
    v: T | None = field(default_factory=Item)  # tpyc: ok

    def __init__(self) -> None:
        print("body")
        self.v = None

    # BUGS.md#generic-dataclass-rejects: the macro's `__eq__` / `__repr__`.
    def __eq__(self, other: "GBag[T]") -> bool:
        return True

    def __repr__(self) -> str:
        return "GBag"


@dataclass
class GBagTwin[T]:
    v: T | None = None

    def __init__(self) -> None:
        print("body")
        self.v = None

    # BUGS.md#generic-dataclass-rejects: the macro's `__eq__` / `__repr__`.
    def __eq__(self, other: "GBagTwin[T]") -> bool:
        return True

    def __repr__(self) -> str:
        return "GBagTwin"


def main() -> None:
    print("factory-narrow", Narrow().v, Narrow(y=1).v, "twin",
          Narrow(int32()).v)
    a = Rec()
    b = Rec(y=1)
    if a.p is not None and b.p is not None:
        # Each object holds its own `Pt`: a write to one is not the other's.
        a.p.x = 9
        print("factory-rec", a.p.x, b.p.x)
    t = Rec(Pt())
    if t.p is not None:
        print("factory-rec-twin", t.p.x)
    print("factory-user-init")
    g = Bag()
    print("factory-user-init-twin")
    h = BagTwin()
    if g.v is not None and h.v is not None:
        print("factory-user-init", g.v.x, h.v.x)
    print("factory-generic")
    gb = GBag[Item]()
    print("factory-generic-twin")
    gt = GBagTwin[Item]()
    print("factory-generic", gb.v is None, gt.v is None)
