# Parameter shapes: a list, a dict, a set, a generic class at
# concrete type arguments, an Optional and a tuple holding a reference,
# each passed on from a @readonly body.
from tpy import readonly, int32
from fixtures import P, Cell, area, total


# dict[str, P]
@readonly
def dict_area(d: dict[str, P]) -> int32:
    return area(d["a"])


@readonly
def report_dict(d: dict[str, P]) -> int32:
    return dict_area(d)  # tpyc: ok


# set[int32]
@readonly
def set_size(s: set[int32]) -> int32:
    return len(s)


@readonly
def report_set(s: set[int32]) -> int32:
    return set_size(s)  # tpyc: ok


# a generic class at concrete type arguments
class Box[T]:
    def __init__(self, value: T) -> None:
        # the class rule for a generic field, not the argument rule
        self.value = value  # tpyc: warning(/may copy T into field/)


@readonly
def box_area(b: Box[P]) -> int32:
    return area(b.value)


@readonly
def report_box(b: Box[P]) -> int32:
    return box_area(b)  # tpyc: ok


# list[Cell]
@readonly
def report_cells(cs: list[Cell]) -> int32:
    return total(cs) + len(cs)  # tpyc: ok


@readonly
def first(cs: list[Cell]) -> readonly[Cell]:
    return cs[0]


# P | None
@readonly
def area_opt(p: P | None) -> int32:
    if p is None:
        return 0
    return area(p)  # tpyc: ok


@readonly
def report_opt(p: P | None) -> int32:
    return area_opt(p)  # tpyc: ok


# tuple[P, int32]
@readonly
def area_tup(t: tuple[P, int32]) -> int32:
    return area(t[0]) * t[1]  # tpyc: ok


@readonly
def report_tup(t: tuple[P, int32]) -> int32:
    return area_tup(t)  # tpyc: ok


def main() -> None:
    p = P(2, 3)
    d = {"a": P(2, 3)}
    st = {1, 2}
    b = Box(P(2, 3))
    print("dict:", report_dict(d), "set:", report_set(st), "box:", report_box(b))
    cs = [Cell(1), Cell(2)]
    print("list:", report_cells(cs))
    c = first(cs)
    # The element handed back is the caller's: a write to it shows.
    cs[0].v = 7
    print("list:", c.v, report_cells(cs))
    print("optional:", report_opt(p), report_opt(None))
    print("tuple:", report_tup((p, 5)))
    p.h = 1
    # the callee reads the caller's objects: a write after the call shows
    d["a"].h = 1
    b.value.h = 1
    st.add(3)
    print("dict:", report_dict(d), "set:", report_set(st), "box:", report_box(b))
    print("optional:", report_opt(p))
    print("tuple:", report_tup((p, 5)))
