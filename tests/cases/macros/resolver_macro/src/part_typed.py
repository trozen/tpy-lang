# A choice by an operand's analyzed type -- one a function macro cannot
# make, since it runs before the body is analyzed -- becomes the plain call
# the resolver answers, analyzed as written.
from tpy import int32
from rq import q_typed_add, q_typed_bump


def add(a: int32, b: int32) -> int32:
    return a + b


class Counter:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def bump(self) -> int32:
        self.n += 1
        return self.n


# Free function: the int32 operands select `add(a, b)`.
def combine(a: int32, b: int32) -> int32:
    return q_typed_add(a, b)  # tpyc: ok


# The selected method mutates the parameter's object: `c` is taken mutable,
# and the mutation shows through the caller's object.
def poke(c: Counter) -> int32:
    return q_typed_bump(c)  # tpyc: ok


def main() -> None:
    print("typed_add", combine(3, 4))
    c = Counter()
    print("typed_mutate", poke(c), poke(c), c.n)
