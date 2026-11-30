# A fresh write of a generic `V | None` local at a payload with no assignment
# (a `const` member): the write rebuilds it in place at the pointer form (a
# reference record) and at the value form (a ValueType record). The dicts stay
# empty: a store of such a payload is refused (setitem.optional_value_shape), so
# the run takes the empty result and the build pins the rebuild.
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import ValueType, int32
from tpy.extern import native


@native("::FixedRef")
class FixedRef:
    n: int32


@native("::FixedVal")
class FixedVal(ValueType):
    n: int32


# a first declaration from the result, then a reassignment from it
def present[V](d: dict[str, V | None], k: str, k2: str) -> str:
    m = d.get(k, None)  # tpyc: warning(/may copy V \| None into local 'm'/)
    first = m is not None
    m = d.get(k2, None)  # the slot's payload is rebuilt  # tpyc: warning(/may copy V \| None into local 'm'/)
    return str(first) + " " + str(m is not None)


def main() -> None:
    dr: dict[str, FixedRef | None] = {}
    dv: dict[str, FixedVal | None] = {}
    print("ref", present(dr, "a", "z"))
    print("val", present(dv, "a", "z"))


main()
