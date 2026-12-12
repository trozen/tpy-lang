# Callable values: a function whose parameter is readonly by `@readonly`
# and its `readonly[...]` twin have one callable type, so both pass at the
# same slots and bind a type parameter the same way.
import asyncio
from typing import Callable, Protocol
from tpy import Fn, Own, int32, readonly
from tpy.coro import Cancellable


class P:
    def __init__(self, w: int32) -> None:
        self.w = w

    @readonly
    def width(self) -> int32:
        return self.w


class Q(P):
    def __init__(self, w: int32) -> None:
        super().__init__(w)


class HasW(Protocol):
    @readonly
    def width(self) -> int32: ...


@readonly
def area_ro(p: P) -> int32:
    return p.w


def area_ex(p: readonly[P]) -> int32:
    return p.w


def run_ro_slot(f: Callable[[readonly[P]], int32], q: readonly[P]) -> int32:
    return f(q)


def run_plain_slot(f: Callable[[P], int32], q: P) -> int32:
    return f(q)


def run_fn_slot(f: Fn[[readonly[P]], int32], q: readonly[P]) -> int32:
    return f(q)


def run_g[T](f: Fn[[T], int32], q: T) -> int32:
    return f(q)


def keep[T](f: Callable[[T], int32]) -> Callable[[T], int32]:
    return f


# `T` inside the callable's parameter type: a list element, an Optional
# payload.
@readonly
def size_ro(xs: list[int32]) -> int32:
    return len(xs)


def size_ex(xs: readonly[list[int32]]) -> int32:
    return len(xs)


def apply_list[T](f: Fn[[list[T]], int32], xs: list[T]) -> int32:
    return f(xs)


@readonly
def opt_ro(p: P | None) -> int32:
    return 0 if p is None else p.w


def opt_ex(p: readonly[P] | None) -> int32:
    return 0 if p is None else p.w


def apply_opt[T](f: Fn[[T | None], int32], x: T | None) -> int32:
    return f(x)


def keep_plain_ro() -> Callable[[P], int32]:
    return keep(area_ro)  # tpyc: ok


def keep_plain_ex() -> Callable[[P], int32]:
    return keep(area_ex)


def lightest(xs: readonly[list[P]]) -> int32:
    # a readonly list and a readonly-taking key agree on `T = readonly[P]`
    return min(xs, key=area_ro).w + min(xs, key=area_ex).w  # tpyc: ok


# Two readonly parameters binding one `T`.
@readonly
def pair_ro(a: P, b: P) -> int32:
    return a.w + b.w


def pair_ex(a: readonly[P], b: readonly[P]) -> int32:
    return a.w + b.w


def keep_pair[T](f: Callable[[T, T], int32]) -> Callable[[T, T], int32]:
    return f


def through_readonly(q: readonly[P]) -> None:
    # the expected type's `readonly[P]` binds `T = readonly[P]`
    k_ro: Callable[[readonly[P]], int32] = keep(area_ro)  # tpyc: ok
    k_ex: Callable[[readonly[P]], int32] = keep(area_ex)  # tpyc: ok
    # two readonly parameters alone bind `T = P`; the annotation binds
    # `T = readonly[P]`, so the readonly `q` passes
    pr: Callable[[readonly[P], readonly[P]], int32] = keep_pair(pair_ro)  # tpyc: ok
    pe: Callable[[readonly[P], readonly[P]], int32] = keep_pair(pair_ex)  # tpyc: ok
    print("cb expected readonly", k_ro(q), k_ex(q))
    print("cb repeated", pr(q, q), pe(q, q))


# A method taking a callable: its slot reads each spelling alike. (A bound
# method or a staticmethod is no value yet, for either spelling:
# BUGS.md#misleading-not-a-variable.)
class Scale:
    def __init__(self, k: int32) -> None:
        self.k = k

    def apply(self, f: Callable[[readonly[P]], int32], q: readonly[P]) -> int32:
        return f(q) * self.k


# A generic function bound at T = P.
@readonly
def gw_ro[T: HasW](p: T) -> int32:
    return p.width()


def gw_ex[T: HasW](p: readonly[T]) -> int32:
    return p.width()


# A field holding a callable.
class Holder:
    def __init__(self, f: Callable[[readonly[P]], int32]) -> None:
        self.f = f


# An async callable value.
@readonly
async def later_ro(p: P) -> int32:
    await asyncio.sleep(0.0)
    return p.w


async def later_ex(p: readonly[P]) -> int32:
    await asyncio.sleep(0.0)
    return p.w


async def drive(f: Callable[[readonly[P]], Own[Cancellable[int32]]],
                q: readonly[P]) -> int32:
    return await asyncio.create_task(f(q))


def main() -> None:
    ps = [P(3), P(1), P(2)]
    q = ps[1]
    # free function as a `min` / `sorted` key and a `map` callable
    print("cb min", min(ps, key=area_ro).w, min(ps, key=area_ex).w)  # tpyc: ok
    # `sorted` builds a new list of the elements, a copy of each `P`
    print("cb sorted", sorted(ps, key=area_ro)[0].w, sorted(ps, key=area_ex)[0].w)  # tpyc: warning(/copies P elements/) warning(/copies P elements/)
    print("cb map", list(map(area_ro, ps)), list(map(area_ex, ps)))  # tpyc: ok
    # Callable / Fn slots, readonly and plain parameter
    print("cb slots ro", run_ro_slot(area_ro, q), run_ro_slot(area_ex, q))  # tpyc: ok
    print("cb slots plain", run_plain_slot(area_ro, q), run_plain_slot(area_ex, q))  # tpyc: ok
    print("cb slots fn", run_fn_slot(area_ro, q), run_fn_slot(area_ex, q))  # tpyc: ok
    # `T` takes `P` from the argument, the callable taking `readonly[P]` too
    print("cb generic slot", run_g(area_ro, q), run_g(area_ex, q))  # tpyc: ok
    # a subclass argument binds `T = Q`, which the callable's `readonly[P]` takes
    print("cb subclass", run_g(area_ro, Q(2)), run_g(area_ex, Q(2)))  # tpyc: ok
    # `T` inside the callable's parameter type binds from the argument
    print("cb list", apply_list(size_ro, [1, 2]), apply_list(size_ex, [1, 2]))  # tpyc: ok
    print("cb optional", apply_opt(opt_ro, q), apply_opt(opt_ex, q))  # tpyc: ok
    # the expected type settles `T = P`, which the callable takes too
    k_pl_ro: Callable[[P], int32] = keep(area_ro)  # tpyc: ok
    k_pl_ex: Callable[[P], int32] = keep(area_ex)
    print("cb expected", k_pl_ro(q), k_pl_ex(q), keep_plain_ro()(q), keep_plain_ex()(q))
    print("cb both readonly", lightest(ps))
    # `T` bound by the callable alone is the core `P`
    k_ro = keep(area_ro)  # tpyc: ok
    k_ex = keep(area_ex)
    print("cb keep", k_ro(q), k_ex(q))  # tpyc: ok
    # a method's callable slot
    s = Scale(10)
    print("cb method", s.apply(area_ro, q), s.apply(area_ex, q))  # tpyc: ok
    # a lambda calling each spelling at a readonly slot
    print("cb lambda", run_ro_slot(lambda p: area_ro(p), q), run_ro_slot(lambda p: area_ex(p), q))
    # a generic function at T = P
    print("cb generic fn", min(ps, key=gw_ro).w, min(ps, key=gw_ex).w,
          run_ro_slot(gw_ro, q), run_ro_slot(gw_ex, q))  # tpyc: ok
    # a field holding each spelling
    h_ro = Holder(area_ro)  # tpyc: ok
    h_ex = Holder(area_ex)
    print("cb field", h_ro.f(q), h_ex.f(q))
    # an async callable value
    print("cb async", asyncio.run(drive(later_ro, q)), asyncio.run(drive(later_ex, q)))  # tpyc: ok
    through_readonly(q)
    q.w = 9  # the callables read the caller's object, not a copy
    through_readonly(q)
    print("cb after", run_ro_slot(area_ro, q), run_ro_slot(area_ex, q), h_ro.f(q), k_ex(q),
          k_pl_ro(q), apply_opt(opt_ex, q))
    print("cb min after", min(ps, key=area_ro).w, max(ps, key=area_ex).w)
