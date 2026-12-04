# A `for` over a call macro whose expansion names existing storage is refused:
# the loop would read the call as a fresh value and copy `ps`
# (BUGS.md#call-macro-expansion-loses-consumer).
from idmacro import m_id


class P:
    def __init__(self, n: int) -> None:
        self.n = n


def main() -> None:
    ps = [P(1), P(2)]
    for p in m_id(ps):  # tpyc: error(/iter.call_macro_source/)
        p.n += 10
    print(ps[0].n, ps[1].n)


main()
