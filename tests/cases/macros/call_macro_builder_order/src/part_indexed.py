# A macro call in the receiver of an indexed method callee (`o.f[T](...)`,
# a TPy spelling): the receiver the call and its indexed alternative share
# is expanded once.
from pm import m_id
from tpy import int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n

    def pick[T](self, v: T) -> T:
        self.n += 1
        return v


def main() -> None:
    q = P(1)
    print("indexed callee", m_id(q).pick[int32](5), q.n)  # tpyc: ok
