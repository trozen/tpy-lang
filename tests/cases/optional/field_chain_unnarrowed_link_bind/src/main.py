# A binding through an unnarrowed Optional link compiles with the warned check
# and aliases the field.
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
    q = h.o.q  # tpyc: warning(/Potential None access/)
    if q is not None:
        print(q.v)
        # Mutate after binding: the write lands in the holder's field.
        q.v += 5
    o = h.o
    if o is not None:
        p = o.q
        if p is not None:
            print(p.v)


def main() -> None:
    f(Holder(1))


main()
