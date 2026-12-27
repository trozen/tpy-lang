# A readonly object reached through a path runs the readonly variant, for an
# operator and for an explicit call alike; its counter is read afterwards.
# One section per path, and per kind of root the path starts from.
from __future__ import annotations
from typing import Iterator
from tpy import Own, Ptr, auto_readonly, int32, readonly
from meters import Dial, Meter, make, runs


class Panel:
    m: readonly[Meter]
    k: Meter
    d: Dial

    def __init__(self, n: int32) -> None:
        self.m = Meter(n)
        self.k = Meter(n + 1)
        self.d = Dial()


class Rack:
    p: Panel
    ms: list[readonly[Meter]]
    ps: list[Panel]

    def __init__(self) -> None:
        self.p = Panel(1)
        self.ms = [Meter(3)]
        self.ps = [Panel(2)]

    @property
    def front(self) -> Panel:
        return self.p

    def first(self) -> Panel:
        return self.p

    @auto_readonly
    def own(self) -> auto_readonly[Panel]:
        return self.p


def panel(n: int32) -> Own[readonly[Panel]]:
    return Panel(n)


def new_panel(n: int32) -> Own[Panel]:
    return Panel(n)


def lend(p: readonly[Panel]) -> readonly[Panel]:
    return p


def nested_field(r: Rack) -> None:
    print("nested field", -r.p.m, r.p.m + 1, 1 + r.p.m, r.p.m.go(), r.p.m.writes)  # tpyc: ok


def element(r: Rack) -> None:
    # An operator on the element itself does not lower
    # (BUGS.md#subscript-elem-record); its explicit call does.
    print("element", r.ms[0].go(), r.ms[0].writes)  # tpyc: ok
    print("element field", -r.ps[0].m, r.ps[0].m + 1, r.ps[0].m.go(), r.ps[0].m.writes)  # tpyc: ok


def call_result_field(r: Rack) -> None:
    print("call result", -r.first().m, r.first().m.go(), r.p.m.writes)  # tpyc: ok


def frame(r: Rack) -> Iterator[int32]:
    yield -r.p.m  # tpyc: ok
    yield r.p.m.go()  # tpyc: ok
    yield r.p.m.writes


def frame_loop(ps: list[readonly[Panel]]) -> Iterator[int32]:
    for p in ps:
        yield -p.k  # tpyc: ok
        yield p.k.go()  # tpyc: ok
        yield p.k.writes


def name_root() -> None:
    m = make(4)
    print("root name", -m, m.go(), m.writes)  # tpyc: ok


def lending_call_root() -> None:
    p = Panel(5)
    # `p` is mutable, what the call lends is not.
    print("root lending call", -lend(p).k, lend(p).k.go(), p.k.writes)  # tpyc: ok


def temporary_root() -> None:
    # Nothing reaches the object afterwards: the shared count is read.
    print("root temporary", -make(6), -panel(6).k, panel(6).k.go(), runs[0])  # tpyc: ok
    print("root temporary field", -new_panel(6).m, new_panel(6).m.go(), runs[0])  # tpyc: ok


def select_root(c: bool, other: Meter) -> None:
    m = make(7)
    # One arm is readonly, so the selected object is.
    print("root select", -(m if c else other), (m if c else other).go(), m.writes)  # tpyc: ok


def select_step_root() -> None:
    rp = panel(8)
    p2 = Panel(2)
    # An explicit call on such a path does not lower
    # (BUGS.md#method-recv-field-chain-rejects).
    print("root or, step", -(rp or p2).k, (rp or p2).k + 1, rp.k.writes)  # tpyc: ok
    # The readonly operand is the one not taken.
    print("root or, step, left", -(p2 or rp).k, (p2 or rp).k + 1, p2.k.writes)  # tpyc: ok


def optional_root(p: Panel | None) -> None:
    if p is not None:
        print("root optional", -p.m, p.m.go(), p.m.writes)  # tpyc: ok


def owned_optional_root(m: Own[readonly[Meter]] | None) -> None:
    if m is not None:
        print("root owned optional", -m, m.go(), m.writes)  # tpyc: ok


def pointer_root(p: Ptr[Panel]) -> None:
    print("root pointer", -p.m, p.m.go(), p.m.writes)  # tpyc: ok


def property_step() -> None:
    rh: readonly[Rack] = Rack()
    print("property", -rh.front.k, rh.front.k.go(), rh.front.k.writes)  # tpyc: ok


def following_call() -> None:
    # What the call lends is as readonly as the object it is called on.
    rh: readonly[Rack] = Rack()
    print("following call", -rh.own().k, rh.own().k.go(), rh.own().k.writes)  # tpyc: ok


def alias_root(p: Panel) -> None:
    # A readonly name for an object that is not.
    al: readonly[Panel] = p
    print("root alias", -al.k, al.k.go(), p.k.writes)  # tpyc: ok


def mutable_control(r: Rack) -> None:
    # Not readonly: the mutating variant runs and counts.
    print("mutable field", -r.p.d, r.p.d.go(), r.p.d.writes)  # tpyc: ok
    print("mutable call result", -r.first().d, r.p.d.writes)  # tpyc: ok


def main() -> None:
    r = Rack()
    nested_field(r)
    element(r)
    call_result_field(r)
    print("frame", [x for x in frame(r)])
    print("frame loop", [x for x in frame_loop([Panel(4)])])
    name_root()
    lending_call_root()
    temporary_root()
    select_root(True, Meter(1))
    select_step_root()
    optional_root(Panel(9))
    owned_optional_root(Meter(9))
    q = Panel(10)
    pointer_root(q)
    property_step()
    following_call()
    alias_root(Panel(11))
    mutable_control(r)
