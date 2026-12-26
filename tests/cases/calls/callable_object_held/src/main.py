# Callable objects next to the refusal of error_callable_object_nocopy: an
# object that cannot be copied where no `Callable` has to hold it, and
# copyable ones a `Callable` holds. Each call counts, so a copy would show.
from typing import Callable
from tpy import Fn, Own, int32, nocopy


@nocopy
class Pinned:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __call__(self) -> int32:
        self.n += 1
        return self.n


class Closing:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __del__(self) -> None:
        pass

    def __copy__(self) -> Own["Closing"]:
        return Closing(self.n)

    def __call__(self) -> int32:
        self.n += 1
        return self.n


class Held[T]:
    x: T
    n: int32

    def __init__(self, x: Own[T]) -> None:
        self.x = x
        self.n = 0

    def __call__(self) -> int32:
        self.n += 1
        return self.n


class Item:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


def run(f: Fn[[], int32]) -> int32:
    return f() + f()


def fn_param() -> None:
    p = Pinned(1)
    # An `Fn` parameter refers to the caller's object.
    print("fn", run(p), p.n, run(Pinned(10)))  # tpyc: ok


def union_member() -> None:
    # The object is the union's own member, not held by the `Callable`.
    u: Callable[[], int32] | Pinned = Pinned(1)  # tpyc: ok
    if isinstance(u, Pinned):
        u.n += 5
        print("union", u.n)


def copy_hook() -> None:
    # `__copy__` makes a class with `__del__` copyable.
    f: Callable[[], int32] = Closing(3)  # tpyc: ok
    f()
    print("hook", f())


def generic() -> None:
    f: Callable[[], int32] = Held(Item(1))  # tpyc: ok
    f()
    print("generic", f())


def main() -> None:
    fn_param()
    union_member()
    copy_hook()
    generic()


main()
