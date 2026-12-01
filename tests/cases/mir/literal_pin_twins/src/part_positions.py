# The str and float32 pins at the body positions MIR lowers beside the free
# function: a constructor's member-inits, a comprehension, a generator body.
from typing import Iterator
from tpy import Own, float32, int32


class Holder:
    n: int32
    f: float32

    def __init__(self, d: dict[str, int32], e: dict[int32, float32]) -> None:  # tpyc: mir(covered)
        self.n = d.get("k", 0)  # subject: member-init, str pin
        self.f = e.get(1, 0.5)  # subject: member-init, float32 pin


def comp(d: dict[str, int32]) -> Own[list[int32]]:  # tpyc: mir(covered)
    xs = [d.get("k", 0) for i in range(2)]  # subject: comprehension
    return xs


def gen(d: dict[int32, float32]) -> Iterator[float32]:  # tpyc: mir(covered)
    yield d.get(1, 0.5)  # subject: generator body


def main() -> None:
    d = {"k": 3}
    h = Holder(d, {})
    print("positions:", h.n, h.f, comp(d), [v for v in gen({})])
