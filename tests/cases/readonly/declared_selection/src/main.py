# A variant matches only if its @readonly requirements and bounds are met by
# declaration (docs/LANGUAGE_FEATURES.md "Const method auto-inference").
# Each set declares the variant TPy runs first: CPython's dispatch stand-in
# runs the first that binds (BUGS.md#dispatch-cpy-stub-first-match-vs-ranking).
from tpy import dispatch, int32
from fixtures import Reader, Tagged
from provider import Gauge, Sealed
import part_callback
import part_dsel
import part_library
import part_members
import part_nested


class LocalGauge:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def read(self) -> int32:
        return self.n

    def tag(self) -> int32:
        return self.n


@dispatch
def select(x: Tagged, v: float) -> int32:
    return 2


@dispatch
def select(x: Reader, v: int32) -> int32:
    return 1


@dispatch
def select_bound(x: Tagged, v: float) -> int32:
    return 2


@dispatch
def select_bound[T: Reader](x: T, v: int32) -> int32:
    return 1


def run(g: Gauge) -> None:
    # Gauge.read is undeclared: Reader is no match, Tagged runs.
    print("imported", select(g, 3))  # tpyc: ok
    print("imported bound", select_bound(g, 3))  # tpyc: ok


def main() -> None:
    g = Gauge(3)
    run(g)
    # The provider in this module: the same answer.
    print("local", select(LocalGauge(4), 3))  # tpyc: ok
    print("local bound", select_bound(LocalGauge(4), 3))  # tpyc: ok
    # Sealed.read is declared readonly: the Reader variant runs.
    print("declared", select(Sealed(5), 3))  # tpyc: ok
    print("declared bound", select_bound(Sealed(5), 3))  # tpyc: ok
    part_nested.main()
    part_callback.main()
    part_library.main()
    part_dsel.main()
    part_members.main()


main()
