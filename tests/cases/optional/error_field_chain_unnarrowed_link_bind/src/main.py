# A binding through an Optional link not yet narrowed (`h.o` may be None) keeps
# refusing; CPython runs it: BUGS.md#unproven-optional-link-field-bind-rejects.
from tpy import int32


class Inner:
    def __init__(self, v: int32) -> None:
        self.v = v


class Mid:
    q: Inner | None

    def __init__(self, v: int32) -> None:
        self.q = Inner(v)


class Holder:
    o: Mid | None

    def __init__(self, v: int32) -> None:
        self.o = Mid(v)


def f(h: Holder) -> None:
    # No `h.o is not None` before the read.
    q = h.o.q  # tpyc: warning(/Potential None access/) error(/decl\.slot_type/)
    if q is not None:
        print(q.v)


def main() -> None:
    f(Holder(1))


main()
