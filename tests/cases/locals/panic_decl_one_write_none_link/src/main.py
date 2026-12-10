# A binding through an unnarrowed Optional link takes the warned check: a None
# link panics where CPython raises AttributeError.
from tpy import int32


class Inner:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


class Mid:
    q: Inner | None

    def __init__(self, v: int32) -> None:
        self.q = Inner(v)


class Holder:
    o: Mid | None

    def __init__(self) -> None:
        self.o = None


def f(h: Holder) -> None:
    q = h.o.q  # tpyc: warning(/Potential None access/)
    if q is not None:
        print(q.v)


f(Holder())
