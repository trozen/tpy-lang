# Optional and union fields filled from a readonly object.
from typing import Optional
from tpy import int32, readonly
from fixtures import Box


class Other:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class Slots:
    a: Box | None
    r: Optional[readonly[Box]]
    u: Box | Other

    def __init__(self) -> None:
        self.a = None
        self.r = None
        self.u = Other(0)


class Same:
    r: Optional[readonly[Box]]

    def __init__(self, x: Optional[readonly[Box]]) -> None:
        # The field declares the parameter's own type.
        self.r = x  # tpyc: warning(/copies readonly\[Box\] \| None into field/)


def value(s: Slots, x: readonly[Box]) -> None:
    s.a = x  # tpyc: warning(/copies Box into field/)
    s.r = x  # tpyc: warning(/copies .*Box.* into field/)
    s.u = x  # tpyc: warning(/copies Box into field/)


def optional(s: Slots, x: readonly[Box] | None) -> None:
    s.a = x  # tpyc: warning(/copies Box \| None into field/)


def readonly_whole(s: Slots, x: readonly[Box | None]) -> None:
    s.r = x  # tpyc: warning(/copies Box \| None into field/)


def readonly_payload(s: Slots, x: readonly[Box] | None) -> None:
    s.r = x  # tpyc: warning(/copies Box \| None into field/)


def show_readonly(name: str, r: readonly[Box] | None, b: Box) -> None:
    if r is not None:
        b.n += 1
        print(name, r.n, b.n)


def show(name: str, s: Slots, b: Box) -> None:
    a = s.a
    if a is not None:
        a.n += 20
        print(name, a.n, b.n)


def main() -> None:
    b = Box(1)
    s = Slots()
    value(s, b)
    show("optional field", s, b)
    show_readonly("readonly optional field", s.r, b)
    match s.u:
        case Box() as x:
            x.n = 30
            print("union field", x.n, b.n)
        case Other():
            print("other")
    optional(s, b)
    show("optional source", s, b)
    optional(s, None)
    print("none", s.a is None)
    same = Same(b)
    show_readonly("same type", same.r, b)
    readonly_whole(s, b)
    show_readonly("readonly of optional", s.r, b)
    readonly_payload(s, b)
    show_readonly("optional of readonly", s.r, b)
