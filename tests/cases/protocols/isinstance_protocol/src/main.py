# isinstance() on static protocols -- compile-time check via if constexpr;
# a scalar check type no argument can be folds to False
from typing import Iterable, Protocol, Sized
from tpy import float32, int32

def describe(items: Sized) -> None:
    if isinstance(items, Sized):
        print("sized:", len(items))
    else:
        print("not sized")

def check_not(items: Sized) -> None:
    if not isinstance(items, Sized):
        print("not sized")
    else:
        print("sized:", len(items))

# A check type no argument can be -- a scalar that does not conform -- still
# folds to False on a protocol parameter (a class or a conformer is refused).
def scalar_check(items: Iterable[int32]) -> None:
    if isinstance(items, int32):  # tpyc: ok
        print("scalar: int32")
    else:
        print("scalar: iterable")

# At a type parameter the protocol's signatures wait for the instantiation,
# but bool has no __iter__, so no Iterable[T] argument is a bool: folds.
def open_check[T](items: Iterable[T]) -> None:
    if isinstance(items, bool):  # tpyc: ok
        print("open: bool")
    else:
        print("open: iterable")

# float is a scalar a class cannot derive and still build
# (BUGS.md#class-derives-scalar-builtin), and not iterable: folds (float32
# is a distinct TPy scalar, not a float).
def float_check(items: Iterable[int32]) -> None:
    if isinstance(items, float):  # tpyc: ok
        print("float: float")
    else:
        print("float: iterable")

class Keyed[T](Protocol):
    def __hash__(self) -> T: ...

class Key:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __hash__(self) -> int32:
        return self.n

# bool's __hash__ returns uint64, not int32: no Keyed[int32] argument is a bool.
def closed_check(g: Keyed[int32]) -> None:
    if isinstance(g, bool):  # tpyc: ok
        print("closed: bool")
    else:
        print("closed: keyed")

class Sized32(Protocol):
    def __len__(self) -> int32: ...

class Named(Protocol):
    def name(self) -> str: ...

# On a protocol union, float conforms to neither member: folds.
def union_check(s: Sized32 | Named) -> None:
    if isinstance(s, float):  # tpyc: ok
        print("union: float")
    else:
        print("union: protocol")

class AddsF64(Protocol):
    def __add__(self, other: int32) -> float: ...

# Only float conforms to AddsF64, and a class deriving float32 fails to
# build (BUGS.md#class-derives-scalar-builtin): folds.
def f64_only(s: AddsF64) -> str:
    if isinstance(s, float32):  # tpyc: ok
        return "float32"
    return "other"

def main() -> None:
    nums: list[int32] = [10, 20, 30]
    describe(nums)
    check_not(nums)
    scalar_check(nums)
    open_check(nums)
    float_check(nums)
    closed_check(Key(2))
    union_check(nums)
    print("f64_only:", f64_only(2.5))

main()
