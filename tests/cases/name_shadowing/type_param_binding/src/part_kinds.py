# Outer bindings of every kind -- a module class, a variable, an import
# alias, a `type` alias, a def -- named like a type parameter: a read in the
# generic finds the type parameter.
import asyncio
from typing import Final as W, Iterator, cast, overload
from tpy import dispatch, int32


class K:
    pass


V = 5

type A = int32


def U() -> int32:
    return 0


# each type parameter shadows a module binding of a different kind
def kinds[K, V, W, A](k: K, v: V, w: W, a: A) -> bool:
    return (cast(K, k) == k and cast(V, v) == v  # tpyc: ok
            and cast(W, w) == w and cast(A, a) == a)  # tpyc: ok


class Holder:
    # the method body's annotations see the method's own `W`, not the import
    def keep[W](self, x: W) -> W:
        y: W = x  # tpyc: ok
        return y

    # a @dispatch variant's body sees its own `W` the same way
    @dispatch
    def kept[W](self, x: W) -> W:
        y: W = x  # tpyc: ok
        return y


# a `typing.overload` implementation's body sees its own `W` (a generic
# method cannot be overloaded, so a free function's)
@overload
def pick[W](x: W) -> W: ...
@overload
def pick[W](x: W, n: int32) -> W: ...
def pick[W](x: W, n: int32 = 0) -> W:
    y: W = x  # tpyc: ok
    return y


# ... and a method's implementation, its class's `W`
class OHolder[W]:
    @overload
    def kept(self, x: W) -> W: ...
    @overload
    def kept(self, x: W, n: int32) -> W: ...
    def kept(self, x: W, n: int32 = 0) -> W:
        y: W = x  # tpyc: ok
        return y


# parameters named like the class's integer type parameter: a read finds the
# parameter
class Took[N: int]:
    k: int32

    def __init__(self, N: int32) -> None:
        self.k = N  # tpyc: ok

    def gen(self, N: int32) -> Iterator[int32]:
        yield N  # tpyc: ok

    async def am(self, N: int32) -> int32:
        await asyncio.sleep(0)
        return N  # tpyc: ok


def main() -> None:
    print("kinds", kinds(1, 2, 3, 4))
    h = Holder()
    print("method body", h.keep(7))
    print("dispatch body", h.kept(7))
    print("overload body", pick(3), pick(4, 1), OHolder[int32]().kept(5),
          OHolder[int32]().kept(6, 1))
    print("module", V, U())
    t = Took[5](2)
    print("param", t.k, list(t.gen(3)), asyncio.run(t.am(4)))
