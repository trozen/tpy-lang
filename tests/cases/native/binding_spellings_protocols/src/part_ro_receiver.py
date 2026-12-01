# A `@readonly` member binding taking a structural protocol argument writes
# no receiver, as its `@readonly` TPy twin does not: a caller reaching it
# through `self` stays const either way.
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Protocol
from tpy import int32, readonly
from tpy.extern import native


class Counts(Protocol):
    @readonly
    def tally(self) -> int32: ...


class Tally(list[int32]):
    @readonly
    def tally(self) -> int32:
        return len(self)


@native
class Looker:
    def __init__(self) -> None: ...

    @readonly
    def look(self, p: Counts) -> int32: ...


class TwinLooker:
    k: int32

    def __init__(self) -> None:
        self.k = 1

    @readonly
    def look(self, p: Counts) -> int32:
        return p.tally() + self.k


class LookHolder:
    b: Looker
    t: TwinLooker

    def __init__(self) -> None:
        self.b = Looker()
        self.t = TwinLooker()

    def via_bind(self, xs: Tally) -> int32:
        # the binding writes no receiver: `self` is const, as in `via_twin`
        return self.b.look(xs)  # tpyc: ok

    def via_twin(self, xs: Tally) -> int32:
        return self.t.look(xs)


class SubLooker(Looker):
    def __init__(self) -> None:
        super().__init__()

    def via_self(self, xs: Tally) -> int32:
        # through the receiver itself: `self` is const
        return self.look(xs)  # tpyc: ok


def main() -> None:
    xs = Tally()
    xs.append(3)
    h = LookHolder()
    s = SubLooker()
    print("ro receiver:", h.via_bind(xs), h.via_twin(xs), s.via_self(xs))
    # `xs` crossed by reference: a later append shows through each
    xs.append(4)
    print("ro receiver: after", h.via_bind(xs), h.via_twin(xs), s.via_self(xs))
