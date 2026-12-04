# Neighbour of generic_callable_partial's losing trial: the `str` overload
# wins here, so its copy of `Pinned` (uncopyable: it has `__del__`) into a
# list is the call's own, refused as that copy is anywhere -- intended.
from tpy import Fn, dispatch, int32


class Pinned:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __del__(self) -> None:
        self.n = 0


@dispatch
def take[V](key: str, v: V) -> int32:
    xs: list[V] = []
    xs.append(v)  # tpyc: error(/cannot copy non-copyable type 'Pinned'/)
    return len(xs)


@dispatch
def take[V](key: int32, v: V) -> int32:
    return 1


@dispatch
def run_fn[U](fn: Fn[[int32], U]) -> U:
    return fn(2)


@dispatch
def run_fn[U](fn: Fn[[str], U]) -> U:
    return fn("a")


def run_pinned[V](val: V) -> None:
    # `len(x)` takes only the `str` trial.
    print(run_fn(lambda x: sum(take(x, val) for i in range(3)) + len(x)))


run_pinned(Pinned(3))
