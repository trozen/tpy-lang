"""Programs with every kind of parameter that a declaration can have: what `T`
stands for, how the parameter is declared with it, and who owns the function."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

# What `T` stands for: the type parameters, in the order they are declared.
KINDS = {
    "free": "T",
    "value": "T: ValueType",
    "object": "T: ReferenceType",
    "sub_value": "T: AnyValue",
    "sub_object": "T: AnyObject",
    "as_value": "S: ValueType, T: S",
    "as_object": "S: ReferenceType, T: S",
}
# A method has a type parameter of its own, bound to one of its class, or
# declares the `T` of its class again.
AGAIN = {"own_value": ("S: ValueType", "T: S"),
         "own_object": ("S: ReferenceType", "T: S"),
         "again_value": ("T: ValueType", "T: Equatable"),
         "again_object": ("T: ReferenceType", "T: Equatable"),
         "again_free": ("T", "T: ValueType")}

FORMS = {
    "bare": "T",
    "readonly": "readonly[T]",
    "own": "Own[T]",
    "iterable": "Iterable[T]",
    "iterable_own": "Iterable[Own[T]]",
    "readonly_iterable_own": "readonly[Iterable[Own[T]]]",
    "own_iterable_own": "Own[Iterable[Own[T]]]",
    "sequence_own": "Sequence[Own[T]]",
    "list": "list[T]",
    "readonly_list": "readonly[list[T]]",
    "own_list": "Own[list[T]]",
    "span": "Span[T]",
    "span_iter": "SpanIter[T]",
    "box": "Box[T]",
    "box_own": "Box[Own[T]]",
    "gives": "Gives[T]",
    "gives_own": "Gives[Own[T]]",
    "uses_own": "Uses[Own[T]]",
}

OWNERS = ("function", "method", "readonly_method", "readonly_function", "protocol",
          "readonly_protocol", "constructor")

PRELUDE = """\
from typing import Iterable, Iterator, Protocol, Sequence
from tpy import (
    Equatable, Own, ReferenceType, Span, SpanIter, ValueType, int32, nocopy, pure, readonly,
)
from tpy.extern import native

class AnyValue(ValueType, Protocol):
    def area(self) -> int32: ...

class AnyObject(ReferenceType, Protocol):
    def area(self) -> int32: ...

class Gives[T](Protocol):
    @readonly
    def __iter__(self) -> Iterator[T]: ...
    @readonly
    def __len__(self) -> int32: ...

class Uses[T](Protocol):
    def use(self, x: T) -> int32: ...

class Box[T]:
    v: list[T]
    def __init__(self) -> None:
        self.v = []

"""


@dataclass(frozen=True)
class Cell:
    """One function. `params`: the type parameters, as declared by who has them."""
    kind: str
    form: str
    owner: str

    @property
    def name(self) -> str:
        return f"{self.kind}__{self.form}__{self.owner}"


def refused(c: Cell) -> bool:
    """What the compiler does not let anybody declare."""
    if c.kind in AGAIN:
        return c.owner not in ("method", "readonly_method")
    # A class cannot bind one of its type parameters to another.
    return c.kind.startswith("as_") and not c.owner.endswith("function")


def cells() -> Iterator[Cell]:
    for kind in (*KINDS, *AGAIN):
        for form in FORMS:
            for owner in OWNERS:
                cell = Cell(kind, form, owner)
                if not refused(cell):
                    yield cell


def declared(c: Cell) -> str:
    of_class, own = AGAIN.get(c.kind, (KINDS.get(c.kind, ""), ""))
    t = FORMS[c.form]
    given = f"x: {t}" + (", s: S" if "S" in of_class else "")
    name = c.name
    if c.owner in ("function", "readonly_function"):
        mark = "@readonly\n" if c.owner.startswith("readonly") else ""
        return f"{mark}def {name}[{of_class}]({given}) -> None:\n    pass\n"
    mark = "    @readonly\n" if c.owner.startswith("readonly") else ""
    body = "        pass"
    if c.owner.endswith("protocol"):
        return (f"class C_{name}[{of_class}](Protocol):\n{mark}    def m(self, {given}) -> None: "
                "...\n")
    if c.owner == "constructor":
        return (f"class C_{name}[{of_class}]:\n    def __init__(self, {given}) -> None:\n"
                f"{body}\n")
    method = f"m[{own}]" if own else "m"
    return (f"class C_{name}[{of_class}]:\n    def __init__(self) -> None:\n{body}\n"
            f"{mark}    def {method}(self, {given}) -> None:\n{body}\n")


def source() -> str:
    return PRELUDE + "\n".join(map(declared, cells())) + "\ndef main() -> None:\n    pass\nmain()\n"


# ----------------------------------------------------------------------- calls

CALLED = """\
class Object:
    n: int32
    def __init__(self, n: int32) -> None:
        self.n = n
    @readonly
    def area(self) -> int32:
        return self.n
    @readonly
    def __eq__(self, o: "Object") -> bool:
        return self.n == o.n

class Number(ValueType):
    n: int32
    def __init__(self, n: int32) -> None:
        self.n = n
    @readonly
    def area(self) -> int32:
        return self.n
    @readonly
    def __eq__(self, o: "Number") -> bool:
        return self.n == o.n

class User:
    n: int32
    def __init__(self) -> None:
        self.n = 0
    def use(self, x: Own[Object]) -> int32:
        self.n = x.n
        return x.n

"""


@dataclass(frozen=True)
class Given:
    """A call of the function of `cell`. `readonly`: with something readonly.
    `stands_for`: the class that is put in for `T`."""
    cell: Cell
    readonly: bool
    stands_for: str

    @property
    def name(self) -> str:
        return f"call_{self.cell.name}__{self.stands_for}{'__readonly' if self.readonly else ''}"

    @property
    def type(self) -> str:
        """The type of what is given, but for whether it is readonly."""
        form, t = self.cell.form, self.stands_for
        if form in ("bare", "readonly", "own"):
            return t
        return {"box": f"Box[{t}]", "span": f"Span[{t}]", "uses_own": "User"}.get(
            form, f"list[{t}]")


def put_in(kind: str) -> tuple[str, ...]:
    """The classes that are tried for `T`: those the compiler takes."""
    if kind == "sub_value":
        return "Number", "Object"  # a protocol below ValueType takes both
    return ("Number",) if "value" in kind or kind == "again_free" else ("Object",)


def calls() -> Iterator[Given]:
    for cell in cells():
        if "protocol" in cell.owner or cell.form in ("span_iter", "box_own"):
            continue  # nothing that a program has fits
        for t in put_in(cell.kind):
            if cell.form == "uses_own" and t == "Number":
                continue
            # Whether a view is readonly has no words yet.
            for readonly in (False, True) if cell.form != "span" else (False,):
                yield Given(cell, readonly, t)


def calling(g: Given) -> str:
    a = f"readonly[{g.type}]" if g.readonly else g.type
    also = f", s: {g.stands_for}" if g.cell.kind.startswith(("as_", "own_")) else ""
    args = "a, s" if also else "a"
    t, of = g.stands_for, f"C_{g.cell.name}"
    if g.cell.owner == "constructor":
        return f"def {g.name}(a: {a}{also}) -> None:\n    {of}({args})\n"
    if g.cell.owner.endswith("function"):
        # What `T` stands for is not found inside another class.
        inside = g.cell.form in ("list", "readonly_list", "own_list", "box", "span",
                                "uses_own")
        types = f"[{', '.join([t] * (2 if also else 1))}]" if inside else ""
        return f"def {g.name}(a: {a}{also}) -> None:\n    {g.cell.name}{types}({args})\n"
    m = f"m[{t}]" if g.cell.kind.startswith("own_") else "m"
    return f"def {g.name}(c: {of}[{t}], a: {a}{also}) -> None:\n    c.{m}({args})\n"


def calling_source(given: list[Given]) -> str:
    return PRELUDE + CALLED + "\n".join(
        [*map(declared, dict.fromkeys(g.cell for g in given)), *map(calling, given)]
    ) + "\ndef main() -> None:\n    pass\nmain()\n"
