# A type parameter a callable's readonly parameter alone binds is the core
# `P` (that callable takes a plain `P` too), for both spellings; a readonly
# argument, a `readonly[P]` annotation or return type (an Optional's payload
# included), an erased Callable argument or an explicit `readonly[P]` type
# argument binds `readonly[P]`. Only the top level of a named function's
# parameter is soft: an erased Callable value, or a position inside the
# parameter, binds as spelled. An awaited call and a tuple assignment's value
# get no expected type from their destination.
import asyncio
from typing import Callable, overload
from tpy import Fn, Own, int32, nocopy, readonly


@nocopy
class P:
    def __init__(self, w: int32) -> None:
        self.w = w


@readonly
def area_ro(p: P) -> int32:
    return p.w


def area_ex(p: readonly[P]) -> int32:
    return p.w


@readonly
def pair_ro(a: P, b: P) -> int32:
    return a.w + b.w


def pair_ex(a: readonly[P], b: readonly[P]) -> int32:
    return a.w + b.w


def bind[T](f: Callable[[T, T], int32]) -> Callable[[T, T], int32]:
    return f


async def hold[T](f: Callable[[T, T], int32]) -> Callable[[T, T], int32]:
    await asyncio.sleep(0.0)
    return f


def make[T](f: Callable[[T], int32]) -> Own[list[T]]:
    return []


def keep1[T](f: Callable[[T], int32]) -> Callable[[T], int32]:
    return f


# Positions inside a callable's parameter: a list's element, a class's type
# argument, a nested callable's parameter.
def count_ex(xs: list[readonly[P]]) -> int32:
    return len(xs)


@readonly
def count_ro(xs: list[P]) -> int32:
    return len(xs)


def keep_seq[T](f: Callable[[list[T]], int32]) -> Callable[[list[T]], int32]:
    return f


@readonly
def count_inner_ro(xs: list[readonly[P]]) -> int32:
    return len(xs)


def count_inner_ex(xs: readonly[list[readonly[P]]]) -> int32:
    return len(xs)


class CbBox[T]:
    def __init__(self, x: Own[T]) -> None:
        self.x = x


def box_w(b: CbBox[readonly[P]]) -> int32:
    return b.x.w


def on_box[T](fn: Fn[[CbBox[T]], int32]) -> int32:
    return 7


def outer_cb(cb: Callable[[readonly[P]], int32]) -> int32:
    return cb(P(2))


def on_outer[T](fn: Callable[[Callable[[T], int32]], int32]) -> int32:
    return 7


# An @overload generic: a function named at its Callable slot ranks by its
# own signature.
@overload
def ov_apply[T](f: Callable[[T], int32], x: T) -> int32: ...
@overload
def ov_apply[T](f: Callable[[T], int32], x: T, n: int32) -> int32: ...
def ov_apply[T](f: Callable[[T], int32], x: T, n: int32 = 0) -> int32:
    return f(x) + n


@overload
def ov_keep[T](f: Callable[[T], int32]) -> Callable[[T], int32]: ...
@overload
def ov_keep[T](f: Callable[[T], int32], n: int32) -> Callable[[T], int32]: ...
def ov_keep[T](f: Callable[[T], int32], n: int32 = 0) -> Callable[[T], int32]:
    return f


async def hold1[T](f: Callable[[T], int32]) -> Callable[[T], int32]:
    await asyncio.sleep(0.0)
    return f


def consume_opt(cb: Callable[[readonly[P]], int32] | None, p: readonly[P]) -> int32:
    return 0 if cb is None else cb(p)


@overload
def consume(cb: Callable[[readonly[P]], int32], p: readonly[P]) -> int32: ...
@overload
def consume(cb: Callable[[readonly[P]], int32], p: readonly[P], n: int32) -> int32: ...
def consume(cb: Callable[[readonly[P]], int32], p: readonly[P], n: int32 = 0) -> int32:
    return cb(p) + n


# An empty list beside the callable and the argument, in every order.
def f_k_e_p[T](key: Fn[[T], int32], xs: list[T], p: T) -> int32:
    return key(p) + len(xs)


def f_k_p_e[T](key: Fn[[T], int32], p: T, xs: list[T]) -> int32:
    return key(p) + len(xs)


def f_e_k_p[T](xs: list[T], key: Fn[[T], int32], p: T) -> int32:
    return key(p) + len(xs)


def f_e_p_k[T](xs: list[T], p: T, key: Fn[[T], int32]) -> int32:
    return key(p) + len(xs)


def optional_pair(x: P, q: readonly[P]) -> None:
    # the two readonly parameters alone bind `T = P`, the Optional slot takes it
    f_ro: Callable[[P, P], int32] | None = bind(pair_ro)  # tpyc: ok
    f_ex: Callable[[P, P], int32] | None = bind(pair_ex)  # tpyc: ok
    if f_ro is not None and f_ex is not None:
        print("core optional pair", f_ro(x, x), f_ex(x, x))
    # a readonly destination: the Optional's payload binds `T = readonly[P]`
    g_ro: Callable[[readonly[P], readonly[P]], int32] | None = bind(pair_ro)  # tpyc: ok
    g_ex: Callable[[readonly[P], readonly[P]], int32] | None = bind(pair_ex)  # tpyc: ok
    if g_ro is not None and g_ex is not None:
        print("core optional ro pair", g_ro(q, q), g_ex(q, q))


async def awaited_pair(x: P, q: readonly[P]) -> None:
    # an awaited result: `T = P` from the callable alone
    f_ro: Callable[[P, P], int32] = await hold(pair_ro)  # tpyc: ok
    f_ex: Callable[[P, P], int32] = await hold(pair_ex)  # tpyc: ok
    print("core awaited pair", f_ro(x, x), f_ex(x, x))
    # no destination reaches an awaited call: an erased Callable argument
    # spells `T = readonly[P]` (a generic function's type argument does not
    # run under CPython)
    c_ro: Callable[[readonly[P], readonly[P]], int32] = pair_ro
    c_ex: Callable[[readonly[P], readonly[P]], int32] = pair_ex
    g_ro: Callable[[readonly[P], readonly[P]], int32] = await hold(c_ro)  # tpyc: ok
    g_ex: Callable[[readonly[P], readonly[P]], int32] = await hold(c_ex)  # tpyc: ok
    print("core awaited ro pair", g_ro(q, q), g_ex(q, q))


def bound_ro() -> Callable[[readonly[P], readonly[P]], int32]:
    return bind(pair_ro)  # tpyc: ok


def bound_ex() -> Callable[[readonly[P], readonly[P]], int32]:
    return bind(pair_ex)  # tpyc: ok


def lever(q: readonly[P]) -> None:
    # `T = readonly[P]` by an annotation or a return type, so a readonly
    # argument passes
    a_ro: Callable[[readonly[P], readonly[P]], int32] = bind(pair_ro)  # tpyc: ok
    a_ex: Callable[[readonly[P], readonly[P]], int32] = bind(pair_ex)  # tpyc: ok
    print("core lever", a_ro(q, q), a_ex(q, q), bound_ro()(q, q), bound_ex()(q, q))


def erased_local(q: readonly[P]) -> None:
    # an erased Callable value's signature is fixed: `T = readonly[P]` as spelled
    c_ro: Callable[[readonly[P]], int32] = area_ro
    c_ex: Callable[[readonly[P]], int32] = area_ex
    k_ro = keep1(c_ro)  # tpyc: ok
    k_ex = keep1(c_ex)  # tpyc: ok
    print("core erased local", k_ro(q), k_ex(q))


def inside_parameter() -> None:
    # inside a parameter the qualifier is part of the type: `T = readonly[P]`
    s_ex = keep_seq(count_ex)  # tpyc: ok
    xs: list[readonly[P]] = [P(1), P(2)]
    # a readonly on the whole parameter takes the plain list too: `T = P`
    s_ro = keep_seq(count_ro)  # tpyc: ok
    ys: list[P] = [P(3)]
    print("core inside parameter", s_ex(xs), s_ro(ys), on_box(box_w),  # tpyc: ok
          on_outer(outer_cb))
    # the whole parameter's readonly is its access; inside it `T = readonly[P]`
    i_ro = keep_seq(count_inner_ro)  # tpyc: ok
    i_ex = keep_seq(count_inner_ex)  # tpyc: ok
    print("core inside readonly parameter", i_ro(xs), i_ex(xs))


async def awaited_optional_arg(q: readonly[P]) -> None:
    # at an Optional parameter an erased Callable argument spells `T = readonly[P]`
    c_ro: Callable[[readonly[P]], int32] = area_ro
    c_ex: Callable[[readonly[P]], int32] = area_ex
    print("core awaited optional arg", consume_opt(await hold1(c_ro), q),  # tpyc: ok
          consume_opt(await hold1(c_ex), q))  # tpyc: ok


def unpacked(q: readonly[P]) -> None:
    # declared targets of a tuple assignment hint no value: an erased
    # Callable argument spells `T = readonly[P]`
    f: Callable[[readonly[P]], int32] = area_ex
    g: Callable[[readonly[P]], int32] = area_ex
    n: int32 = 0
    c_ro: Callable[[readonly[P]], int32] = area_ro
    f, n = keep1(c_ro), 1  # tpyc: ok
    g, n = keep1(g), n + 1  # tpyc: ok
    print("core unpacked", f(q) + n, g(q))


async def overloaded(q: readonly[P]) -> None:
    # an overloaded callee's parameter hints no argument: an erased Callable
    # argument spells `T = readonly[P]` (BUGS.md#overload-arg-shared-param-hint-deferred)
    c_ro: Callable[[readonly[P]], int32] = area_ro
    c_ex: Callable[[readonly[P]], int32] = area_ex
    f: Callable[[readonly[P]], int32] = await hold1(c_ro)  # tpyc: ok
    g: Callable[[readonly[P]], int32] = await hold1(c_ex)  # tpyc: ok
    print("core overloaded", consume(f, q), consume(g, q))  # tpyc: ok


def ov_values(p: P, q: readonly[P]) -> None:
    # a lambda and an erased Callable local at the @overload generic's slot
    c: Callable[[readonly[P]], int32] = area_ex
    print("core ov values", ov_apply(lambda v: v.w, p), ov_apply(lambda v: v.w, p, 1),
          ov_apply(c, q), ov_apply(c, q, 2))  # tpyc: ok
    k: Callable[[P], int32] = ov_keep(lambda v: v.w + 1, 0)  # tpyc: ok
    k2 = ov_keep(c)  # tpyc: ok
    print("core ov kept values", k(p), k2(q), k2(p))


def empties(q: readonly[P], p: P) -> None:
    # `[]` says nothing about `T`: the callable and the argument decide it
    print("core empty ro", f_k_e_p(area_ro, [], q), f_k_p_e(area_ro, q, []),
          f_e_k_p([], area_ro, q), f_e_p_k([], q, area_ro))  # tpyc: ok
    print("core empty ex", f_k_e_p(area_ex, [], q), f_k_p_e(area_ex, q, []),
          f_e_k_p([], area_ex, q), f_e_p_k([], q, area_ex))  # tpyc: ok
    print("core empty plain", f_k_e_p(area_ex, [], p), f_e_k_p([], area_ro, p))


def main() -> None:
    x = P(5)
    optional_pair(x, x)
    asyncio.run(awaited_pair(x, x))
    lever(x)
    erased_local(x)
    inside_parameter()
    asyncio.run(awaited_optional_arg(x))
    unpacked(x)
    asyncio.run(overloaded(x))
    ov_values(x, x)
    empties(x, P(6))
    # `make` binds `T = P` from the callable alone: its list holds writable `P`s
    xs_ro = make(area_ro)  # tpyc: ok
    xs_ex = make(area_ex)  # tpyc: ok
    xs_ro.append(P(1))
    xs_ex.append(P(1))
    xs_ro[0].w += 4  # tpyc: ok
    xs_ex[0].w += 4  # tpyc: ok
    print("core make written", xs_ro[0].w, xs_ex[0].w)
    print("core ov_apply", ov_apply(area_ro, x), ov_apply(area_ex, x), ov_apply(area_ex, x, 1))
    o_ro: Callable[[P], int32] = ov_keep(area_ro)  # tpyc: ok
    o_ex: Callable[[P], int32] = ov_keep(area_ex, 1)  # tpyc: ok
    x.w = 8  # the callables read the caller's object, not a copy
    print("core ov_keep", o_ro(x), o_ex(x))
