# A readonly generic `V | None` local first declared from an open
# `Own[readonly[V] | None]` call result is refused, as the pointer local
# of a reference V refuses it: no row takes such a result into const
# storage of the local's own
# (BUGS.md#generic-optional-readonly-own-call-refused).
from tpy import Own, int32, readonly


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def mk_ro[V](x: V) -> Own[readonly[V] | None]:
    return x


def f[V](x: V, c: bool) -> bool:
    m = mk_ro(x)  # the refused first declaration  # tpyc: error(/decl\.opt_slot_const/)
    if c:
        m = None
    return m is None


def main() -> None:
    print(f(P(4), False))


main()
