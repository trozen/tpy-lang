# A constant looked up in a set is rounded to a float32 key as one stored there
# is; in a list or a dict's values it is not. The CPython stubs do not round.
from tpy import float32


# The type parameter named as the set's own, by another name, and none.
class Same[T](set[T]):
    pass


class Renamed[E](set[E]):
    pass


class Floats(set[float32]):
    pass


def stored(s: set[float32]) -> None:
    print("set", 0.1 in s, 16777217 in s, 0.2 in s)
    # Python answers False (BUGS.md#float32-needle-literal-converted).
    print("in place", 0.1 in {float32(0.1)}, 16777217 in {float32(16777216)})


# One key type, one answer (BUGS.md#float32-needle-literal-converted).
def subclasses(same: Same[float32], renamed: Renamed[float32], floats: Floats) -> None:
    print("subclass", 16777217 in same, 16777217 in renamed, 16777217 in floats)
    print("subclass", 0.1 in same, 0.1 in renamed, 0.1 in floats, 0.2 in floats)


def by_value(ys: list[float32], v: dict[str, float32]) -> None:
    print("list", 0.1 in ys, 0.5 in ys)
    print("values", 0.1 in v.values(), 0.5 in v.values())


def main() -> None:
    s: set[float32] = {0.1}
    s.add(16777216)
    stored(s)
    same = Same[float32]()
    renamed = Renamed[float32]()
    floats = Floats()
    for v in s:
        same.add(v)
        renamed.add(v)
        floats.add(v)
    subclasses(same, renamed, floats)
    # Converted: BUGS.md#float32-literal-slot-retype-skipped.
    by_value([float32(0.1), 0.5], {"a": 0.1, "b": 0.5})


main()
