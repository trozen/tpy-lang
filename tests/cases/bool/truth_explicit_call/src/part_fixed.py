# The explicit call as the truth test of `bool` mapped over a list
# parameter, a walrus operand and a stored Optional element.
from tpy import int32


class B:
    def __init__(self, v: bool) -> None:
        self.v = v

    def __bool__(self) -> bool:
        return self.v


def mapper(xs: list[B]) -> None:
    # `bool` at a callable slot and in a written lambda
    print("fixed map", list(map(bool, xs)), list(map(lambda b: bool(b), xs)))  # tpyc: ok


def walrus(z: bool) -> None:
    t = B(False)
    # the walrus's value is the tested operand
    if (w := t) and z:  # tpyc: ok
        print("fixed walrus in", w.v)
    else:
        print("fixed walrus out")


def elem() -> None:
    xs: list[B | None] = [B(False), None, B(True)]
    # a stored Optional element: present and its payload's test
    print("fixed elem", bool(xs[0]), bool(xs[1]), bool(xs[2]))  # tpyc: ok


def main() -> None:
    mapper([B(False), B(True)])
    walrus(True)
    elem()
