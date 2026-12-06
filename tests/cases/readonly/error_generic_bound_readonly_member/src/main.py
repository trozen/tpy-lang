# A readonly type argument meets a protocol bound only through members a
# readonly receiver may run, as the concrete `readonly[C]` call does.
from typing import Protocol
from tpy import int32, readonly


class C:
    n: int32

    def __init__(self) -> None:
        self.n = 1

    def get(self) -> int32:
        return self.n


class Get(Protocol):
    def get(self) -> int32: ...


def gen[T: Get](x: T) -> int32:
    return x.get()


def ro(c: readonly[C]) -> None:
    print(gen(c))  # tpyc: error(/Type argument 'readonly\[C\]' does not satisfy bound 'Get'.*'C\.get' is not declared readonly -- if it does not write self, mark it '@readonly'/)


ro(C())
