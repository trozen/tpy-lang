# A union passed where its own type is expected needs no conversion: the same
# members in either order, a `Literal` member at its plain type, and a read
# narrowed from a variable of that type.
from typing import Literal
from tpy import int32


def show(label: str, v: int32 | str | None) -> None:
    if v is None:
        print(label, "none")
    elif isinstance(v, str):
        print(label, "str", v)
    else:
        print(label, "int", v)


def kind(v: int32 | str) -> str:
    return "str" if isinstance(v, str) else "int"


def reordered(p: str | int32) -> None:
    print("reordered", kind(p))  # tpyc: ok


def literal_member(p: Literal[1, 2] | str) -> None:
    print("literal", kind(p))  # tpyc: ok


# narrowed, at an argument, a return, an append, in a closure and a loop
def argument(p: int32 | str | None) -> None:
    if p is not None:
        show("argument", p)  # tpyc: ok


def returned(p: int32 | str | None) -> int32 | str | None:
    if p is not None:
        return p  # tpyc: ok
    return 0


def appended(xs: list[int32 | str | None], p: int32 | str | None) -> None:
    if p is not None:
        xs.append(p)  # tpyc: ok
    print("appended", len(xs))


def closure(p: int32 | str | None) -> None:
    def inner() -> None:
        if p is not None:
            show("closure", p)  # tpyc: ok
    inner()


def loop(xs: list[int32 | str | None]) -> None:
    for x in xs:
        if x is not None:
            show("loop", x)  # tpyc: ok


def main() -> None:
    reordered(7)
    reordered("ab")
    literal_member(2)
    literal_member("one")
    argument(3)
    argument(None)
    show("returned", returned("x"))
    show("returned", returned(None))
    appended([], 4)
    appended([], None)
    closure("c")
    loop([1, None, "z"])
