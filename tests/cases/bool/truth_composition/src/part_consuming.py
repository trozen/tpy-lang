# A fresh value whose truth dunder consumes it, tested once: the test's
# call takes the value itself as its receiver, as the explicit call does,
# at every position (loop body, generator, lambda, comprehension filter),
# and under `bool(a or b)` / a used `not`, which jump as `if` does.
from typing import Callable, Iterator, Self
from tpy import Own, int32


class Tok:
    def __init__(self, v: bool) -> None:
        self.v = v

    def __bool__(self: Own[Self]) -> bool:
        print("Tok.__bool__", self.v)
        return self.v


def mk(v: bool) -> Own[Tok]:
    return Tok(v)


def gen(n: int32) -> Iterator[int32]:
    for i in range(n):
        # generator: the implicit test beside its explicit twin
        if mk(i > 0):  # tpyc: ok
            yield i
        if mk(i > 0).__bool__():
            yield i


def main() -> None:
    n = 0
    for i in range(3):
        # loop body: consumed once per iteration
        if mk(i > 0):  # tpyc: ok
            n += 1
        if mk(i > 0).__bool__():
            n += 1
    print("consuming loop", n)
    # lambda body
    f: Callable[[bool], bool] = lambda v: bool(mk(v))  # tpyc: ok
    a = f(True)
    b = f(False)
    print("consuming lambda", a, b)
    # comprehension filter
    picked = [i for i in range(3) if mk(i > 0)]  # tpyc: ok
    print("consuming comp", picked)
    got = list(gen(2))
    print("consuming gen", got)
    tested_selects(True)
    tested_selects(False)
    stored_lengths()


class Quiet:
    def __init__(self, v: bool) -> None:
        self.v = v

    def __bool__(self: Own[Self]) -> bool:
        return self.v


def tested_selects(c: bool) -> None:
    a = Quiet(False)
    b = Quiet(True)
    # each operand's consuming __bool__ is the single call that takes it
    r = bool(a or b)  # tpyc: ok
    n = not (Quiet(True) or Quiet(False))  # tpyc: ok
    # through an inner ternary arm and a nested group
    t = bool((Quiet(c) if c else Quiet(False)) or Quiet(True))  # tpyc: ok
    g = bool((Quiet(False) and Quiet(True)) or Quiet(c))  # tpyc: ok
    x = Quiet(c)
    y = Quiet(False)
    d = Quiet(True)
    # the inner ternary's chosen name is consumed once
    k = bool((x if c else y) or d)  # tpyc: ok
    print("consuming tested", r, n, t, g, k)



class Span0:
    def __len__(self: Own[Self]) -> int32:
        return 0


def my_any[T](xs: list[T]) -> bool:
    for x in xs:
        if x:
            return True
    return False


def stored_lengths() -> None:
    # a readonly consuming __len__ over stored elements (all / any /
    # filter(None)): it writes nothing, so it runs on each element in place
    xs = [Span0(), Span0()]
    k = 0
    for _ in filter(None, xs):  # tpyc: ok
        k += 1
    print("consuming len", any(xs), all(xs), k)
    # the TPy twin of any() over an open T runs the same test
    print("consuming len twin", my_any(xs))  # tpyc: ok
