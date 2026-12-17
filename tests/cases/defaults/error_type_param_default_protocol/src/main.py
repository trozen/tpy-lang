# A protocol method's default resolves in the protocol's body: `-A()` calls
# the protocol's type parameter `A` there, not the module's import of `A`.
from typing import Protocol
from tpy import int32 as A


class P[A](Protocol):
    def f(self, x: int = -A(), *, bias: int = 0) -> int: ...  # tpyc: error(/A parameter default cannot construct the call's type argument `A`/)


class C:
    def f(self, x: int = 9, *, bias: int = 0) -> int:
        return x + bias


def call(p: P[A]) -> int:
    return p.f(bias=1)


def main() -> None:
    print(call(C()))


main()
