# fn_callable_borrow_result: generic `T | None` callable results at T = Rec
# behave as their concrete twins (`opt_val_or_ptr_t<T>` is `Rec*`).
from typing import Callable
from tpy import Fn
from fixtures import Rec, pick


def apply[T](f: Fn[[T], T | None], x: T) -> T | None:
    return f(x)


def take_first[T](f: Fn[[Rec], T | None], r: Rec) -> T | None:
    return f(r)


def via_lambda[T](x: T, r: Rec) -> T | None:
    return take_first(lambda q: x, r)


class Box[T]:
    def __init__(self, f: Callable[[T], T | None]) -> None:
        self.f = f

    def run(self, x: T) -> T | None:
        return self.f(x)


# generic function: `Fn[[T], T | None]` at T = Rec aliases the argument.
def sec_generic_fn() -> None:
    a = Rec(1)
    r = apply(pick, a)  # tpyc: ok
    if r is not None:
        r.n += 1
    print("generic fn:", a.n)


# generic class field: `Callable[[T], T | None]` at T = Rec.
def sec_generic_field() -> None:
    a = Rec(1)
    b = Box[Rec](pick)  # tpyc: ok
    r = b.run(a)
    if r is not None:
        r.n += 2
    print("generic field:", a.n)


# generic lambda: its declared result is the trait form, `Rec*` at T = Rec.
def sec_generic_lambda() -> None:
    a = Rec(1)
    z = Rec(0)
    r = via_lambda(a, z)  # tpyc: ok
    if r is not None:
        r.n += 3
    print("generic lambda:", a.n)


def main() -> None:
    sec_generic_fn()
    sec_generic_lambda()
    sec_generic_field()
