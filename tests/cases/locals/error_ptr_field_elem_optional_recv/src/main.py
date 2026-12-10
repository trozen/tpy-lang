# An Optional field read off a `Ptr` field of a list element is refused,
# located (BUGS.md#ptr-receiver-optional-field-dot); a g++ error before.
from __future__ import annotations
from tpy import Ptr, int32


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class H:
    o: A | None

    def __init__(self, n: int32) -> None:
        self.o = A(n)


class W:
    pp: Ptr[H]

    def __init__(self, h: H) -> None:
        self.pp = h


def main() -> None:
    h = H(1)
    ws = [W(h)]
    # The element's `Ptr` field names `h`: no read gate takes this receiver.
    o = ws[0].pp.o  # tpyc: error(/field\.receiver_shape/)
    if o is not None:
        print(o.n)


main()
