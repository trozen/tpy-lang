# An INT type parameter binds its name in the generic's body: every read
# there is the generic's argument, never the module's `N`.
import asyncio
from typing import Final, Iterator
from tpy import Array, Fn, int32

N: Final[int32] = 99


def apply(f: Fn[[], int32]) -> int32:
    return f()


class Box[N: int]:
    k: int32

    # ctor
    def __init__(self) -> None:
        self.k = N  # tpyc: ok

    # method, lambda, comprehension, genexpr
    def reads(self) -> int32:
        xs = [N for _ in range(2)]  # tpyc: ok
        return N + apply(lambda: N) + sum(xs) + sum(N for _ in range(1))  # tpyc: ok

    # nested def
    def nested(self) -> int32:
        def inner() -> int32:
            return N  # tpyc: ok
        return inner()

    # genexpr in a nested def
    def nested_genexpr(self) -> int32:
        def inner() -> int32:
            return sum(N for _ in range(2))  # tpyc: ok
        return inner()

    # generator
    def gen(self) -> Iterator[int32]:
        yield N  # tpyc: ok


class Base:
    concept: int32

    def __init__(self) -> None:
        self.concept = 41


# inherited member whose C++ spelling (`concept_`) is the type parameter's name
class Sub[concept_: int](Base):
    def __init__(self) -> None:
        super().__init__()

    def get(self) -> int32:
        return concept_  # tpyc: ok


# INT type parameter named like a C++ keyword, read in a body
class KwBox[double: int]:
    def get(self) -> int32:
        return double  # tpyc: ok


# integer type parameters named like names the generated code uses
class Made[F_make: int]:
    def m(self) -> int32:
        return sum(i for i in list(range(3))) + F_make  # tpyc: ok


class Waking[waker: int]:
    async def am(self) -> int32:
        await asyncio.sleep(0)
        return waker  # tpyc: ok


class Obj[obj: int]:
    def get(self) -> int32:
        return obj  # tpyc: ok


# genexpr in a nested def of a free generic: admitted and generic over `N`
# (not called: no call reaches a function's integer type parameter yet)
def nested[N: int](a: Array[int32, N]) -> int32:
    def inner() -> int32:
        return sum(N for _ in range(1))  # tpyc: ok
    return inner()


def main() -> None:
    b = Box[3]()
    print("ctor", b.k)
    print("method", b.reads())
    print("nested", b.nested())
    print("generator", list(b.gen()))
    print("nested genexpr", b.nested_genexpr())
    print("module", N)
    s = Sub[7]()
    print("inherited", s.concept, s.get())
    print("keyword", KwBox[5]().get())
    print("generated", Made[1]().m(), asyncio.run(Waking[2]().am()), Obj[3]().get())


main()
