# No cycle: a tuple over a record without `__init__` whose list element type
# is defined later in the module.
from __future__ import annotations

from tpy import int32


class R:
    xs: list[Later]


class Mid:
    t: tuple[R, int32]  # std::tuple<R, int32_t> while `Later` is incomplete


class Later:
    v: int32 = 3


def main() -> None:
    r = R()
    r.xs = [Later(), Later()]
    m = Mid()
    m.t = (r, 4)
    m.t[0].xs[0].v = 9  # mutated in place, read back below
    print("acyclic:", m.t[1], len(m.t[0].xs), m.t[0].xs[0].v, m.t[0].xs[1].v)  # tpyc: ok
