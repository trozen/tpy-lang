# An arithmetic operator on a readonly object of a user class runs the method
# its explicit call would run, at every position.
from tpy import Own, int32, readonly
from fixtures import Vec, make
import meters
import part_bodies
import part_classes
import part_pairs
import part_paths
import part_rebound
import part_results
import part_unchanged


class Line:
    start: Vec

    def __init__(self, start: Own[Vec]) -> None:
        self.start = start

    # `self` is readonly here, and so is its field.
    @readonly
    def shifted(self) -> int32:
        return self.start + 1  # tpyc: ok

    def __add__(self, k: int32) -> int32:
        return self.start.n + k

    @readonly
    def on_self(self) -> int32:
        return self + 10  # tpyc: ok


def binary(v: readonly[Vec]) -> None:
    print("binary", v + 1, v - 1, v // 2, v % 4, v & 3, v << 1)  # tpyc: ok
    print("fresh", (v * 3).n)  # tpyc: ok


def reflected(v: readonly[Vec]) -> None:
    # The readonly object is the right operand: its reflected method answers.
    print("reflected", 1 + v, 20 - v)  # tpyc: ok


def unary(v: readonly[Vec]) -> None:
    print("unary", -v, +v, ~v)  # tpyc: ok


def field(ln: readonly[Line]) -> None:
    print("field", ln.start + 1, -ln.start)  # tpyc: ok


def loop(vs: readonly[list[Vec]]) -> None:
    for v in vs:
        print("loop", v + 1, -v)  # tpyc: ok


def comprehension(vs: readonly[list[Vec]]) -> None:
    sums = [v + 1 for v in vs]  # tpyc: ok
    negs = [-v for v in vs]  # tpyc: ok
    print("comprehension", sums, negs)


def not_none(v: readonly[Vec] | None) -> None:
    if v is not None:
        print("not none", v + 1, 1 + v, -v)  # tpyc: ok


def match_arm(v: readonly[Vec] | None) -> None:
    match v:
        case Vec():
            print("match", v + 1, 1 + v, -v)  # tpyc: ok
        case None:
            print("match none")


def owned() -> None:
    v = make(7)
    print("owned", v + 1, 1 + v, -v)  # tpyc: ok
    # No name holds the operand.
    print("temporary", make(8) + 1, 1 + make(8), -make(8))  # tpyc: ok


top = meters.make(9)
print("module", top + 1, 1 + top, -top, top.go(), top.writes)  # tpyc: ok


def reads_global() -> None:
    print("global", top + 1, 1 + top, -top, top.go(), top.writes)  # tpyc: ok


def main() -> None:
    reads_global()
    v = Vec(7)
    binary(v)
    reflected(v)
    unary(v)
    ln = Line(Vec(4))
    field(ln)
    print("self", ln.shifted(), ln.on_self())
    loop([Vec(1), Vec(2)])
    comprehension([Vec(1), Vec(2)])
    not_none(v)
    match_arm(v)
    match_arm(None)
    owned()
    part_bodies.main()
    part_classes.main()
    part_pairs.main()
    part_paths.main()
    part_rebound.main()
    part_results.main()
    part_unchanged.main()


main()
