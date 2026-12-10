# fn_callable_borrow_result: the shapes next to each refused one that keep
# compiling -- a nested callable, a tuple result at None, an Fn or object at
# a storage Callable, and the owning spellings a refusal names.
from typing import Callable
from tpy import Fn, Own, int32, copy
from fixtures import Rec, pick


def half(n: int32) -> int32 | None:
    return n // 2


def none_pair(r: Rec) -> tuple[None, int32]:
    return (None, r.n)


def mk_c(r: Rec) -> Own[Rec] | None:
    return Rec(r.n + 1)


def first_of[T](fs: list[Callable[[T], T | None]], x: T) -> T | None:
    return fs[0](x)


class Slot[T]:
    f: Callable[[T], T | None] | None

    def __init__(self) -> None:
        self.f = None


def second[T](f: Callable[[Rec], tuple[T, int32]], r: Rec) -> int32:
    a, b = f(r)
    return b


class Halver:
    def __call__(self, n: int32) -> int32 | None:
        return n // 2


def as_callable(f: Fn[[int32], int32 | None], x: int32) -> int32 | None:
    cb: Callable[[int32], int32 | None] = f
    return cb(x)


def run(f: Callable[[int32], int32 | None], x: int32) -> int32 | None:
    return f(x)


def owning(f: Callable[[Rec], Own[Rec] | None], a: Rec) -> int32:
    r = f(a)
    return r.n if r is not None else 0


def copying(f: Callable[[Rec], Own[Rec | None]], a: Rec) -> None:
    r = f(a)
    if r is not None:
        r.n += 100


def mk_gen[T](x: T) -> Own[T] | None:
    return copy(x)


def fwd_gen[T](x: T) -> Own[T] | None:
    return mk_gen(x)


# nested callable: a list of callables and a class field at T = Rec and
# int32 take the twin's form.
def sec_nested() -> None:
    a = Rec(1)
    r = first_of([pick], a)  # tpyc: ok
    if r is not None:
        r.n += 1
    s = Slot[Rec]()
    s.f = pick
    print("nested:", a.n, first_of([half], 9), s.f is not None)


# tuple result at T = None: None is a value on both sides.
def sec_tuple_none() -> None:
    print("tuple none:", second(none_pair, Rec(7)))  # tpyc: ok


# storage Callable: an Fn value and an object both fit `int32 | None` (a
# stateless object: BUGS.md#stateful-callable-store-copy-silent).
def sec_storage() -> None:
    h = Halver()
    print("storage:", as_callable(lambda n: n * 3, 4), run(h, 9))  # tpyc: ok


# owning spellings: the callee's own `Own[Rec] | None`, and a borrowing
# callee copied into an `Own[Rec | None]` slot.
def sec_owning() -> None:
    a = Rec(1)
    copying(lambda q: copy(pick(q)), a)  # tpyc: ok
    print("owning guard:", owning(mk_c, a), a.n)


# generic `Own[T] | None` forwarded is fresh, as the concrete twin's is: a
# copy by design (`copy(x)`), read only
# (BUGS.md#own-optional-call-local-field-write-rejects).
def sec_generic_own() -> None:
    a = Rec(1)
    r = fwd_gen(a)  # tpyc: ok
    print("generic own:", r is not None and r.n == a.n)


def main() -> None:
    sec_nested()
    sec_tuple_none()
    sec_storage()
    sec_owning()
    sec_generic_own()
