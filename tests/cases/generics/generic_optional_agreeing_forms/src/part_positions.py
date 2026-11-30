# The positions the refusal covers, at agreeing arguments: a constructor
# local, a nested def's local, a walrus, a dict formed without `.get`.
from typing import Iterator
from tpy import int32


class C:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class H[T]:
    x: bool

    def __init__(self, v: T) -> None:
        p: T | None = v  # constructor local  # tpyc: ok
        self.x = p is not None


def outer[T](x: T) -> bool:
    def inner() -> bool:
        p: T | None = x  # nested def local  # tpyc: ok
        return p is None
    return inner()


def show_opt[T](o: T | None) -> bool:
    return o is not None


def gen_walrus[T](x: T, o: T | None = None) -> Iterator[bool]:
    # A frame walrus first binding the local is refused (res.local_storage):
    # this one rebinds it, through the assignment's conversion.
    p: T | None = None
    yield show_opt(p := o)  # walrus copy of a parameter  # tpyc: ok
    p = x
    yield p is not None


def main() -> None:
    # read-only: the local only answers `is not None`, at a class and a value
    print("ctor local", H(C(1)).x, H(3).x)
    print("nested def", outer(C(1)), outer(3))
    print("walrus", list(gen_walrus(C(1))), list(gen_walrus(3)))
    # the dict is formed and read without `.get`: nothing to refuse
    d: dict[str, int32 | None] = {"a": None, "b": 2}  # tpyc: ok
    b = d["b"]
    print("dict formed", d["a"] is None, b)
