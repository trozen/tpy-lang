# A call's result destination binds the type arguments its arguments leave
# open; a `T` only a readonly callback bound, to `P`, rises to `readonly[P]`
# when the destination spells it, and no width, default or other type
# argument changes.
import asyncio
from typing import Callable
from tpy import Own, float32, int8, int32, int64, readonly
from tpy.extern import DefaultInt, type_param_default
from part_callbacks import P, Q, area_ex, area_ro, keep


def make[T](f: Callable[[T], int32]) -> Own[list[T]]:
    return []


def duo[T, U](f: Callable[[T], int32], x: U) -> tuple[int32, U]:
    return 0, x


def kept_ro() -> Callable[[readonly[P]], int32] | None:
    return keep(area_ro)  # tpyc: ok


def kept_ex() -> Callable[[readonly[P]], int32] | None:
    return keep(area_ex)  # tpyc: ok


@type_param_default(V=DefaultInt)
def duo3[T, U, V](f: Callable[[T], int32], x: U, xs: list[V]) -> tuple[U, int32]:
    return x, 0


def show[X](x: X) -> tuple[float32, int32]:
    print("cb dest show", x)
    return 0.0, 0


@type_param_default(T=DefaultInt)
def create[T](x: T = 5000000000) -> tuple[T, int32]:
    return x, 7


def pair[T, U](f: Callable[[T], int32], x: U) -> tuple[Callable[[T], int32], U]:
    return f, x


def pair_i32[T](f: Callable[[T], int32]) -> tuple[Callable[[T], int32], int32]:
    return f, 7


def both[T, U](f: Callable[[T], int32],
               g: Callable[[U], int32]) -> tuple[Callable[[T], int32], Callable[[U], int32]]:
    return f, g


class Gen[T]:
    def __init__(self, f: Callable[[T], int32]) -> None:
        self.f = f


def read_q(q: readonly[Q]) -> int32:
    return q.w + 1


@readonly
def sink_ro(xs: list[readonly[P]]) -> int32:
    return len(xs)


def sink_ex(xs: readonly[list[readonly[P]]]) -> int32:
    return len(xs)


async def first[T](xs: list[T]) -> T:
    await asyncio.sleep(0.0)
    return xs[0]


async def no_await_hint(v: float) -> None:
    # an await's destination does not type its operand: `round` stays an int
    x: int8 = await first([round(v) // 10])
    print("cb dest awaited", x)


def optional_dests(q: readonly[P]) -> None:
    # the return type's Optional member raises `T`, so a readonly `q` passes
    k_ro = kept_ro()
    k_ex = kept_ex()
    if k_ro is not None and k_ex is not None:
        print("cb dest return", k_ro(q), k_ex(q))
    # an Optional tuple's payload raises `T` and leaves `U` as the argument
    m_ro: tuple[Callable[[readonly[P]], int32], int32] | None = pair(area_ro, 1)  # tpyc: ok
    m_ex: tuple[Callable[[readonly[P]], int32], int32] | None = pair(area_ex, 1)  # tpyc: ok
    if m_ro is not None and m_ex is not None:
        print("cb dest optional tuple", m_ro[1], m_ex[1], m_ro[0](q), m_ex[0](q))
    # a record constructor's destination raises the class's `T`
    h_ro: Gen[readonly[P]] = Gen(area_ro)  # tpyc: ok
    h_ex: Gen[readonly[P]] = Gen(area_ex)  # tpyc: ok
    print("cb dest ctor", h_ro.f(q), h_ex.f(q))


def main() -> None:
    q = P(9)
    # `U` takes the argument's float, which the destination's float matches
    d_ro: tuple[int32, float] | None = duo(area_ro, 16777217.0)  # tpyc: ok
    d_ex: tuple[int32, float] | None = duo(area_ex, 16777217.0)  # tpyc: ok
    if d_ro is not None and d_ex is not None:
        print("cb dest duo", int32(d_ro[1]), int32(d_ex[1]))
    # a nested call's destination does not narrow `U` to float32
    s_ro: tuple[float32, int32] = show(int32(duo3(area_ro, 16777217.0, [])[0]))
    s_ex: tuple[float32, int32] = show(int32(duo3(area_ex, 16777217.0, [])[0]))
    print("cb dest nested", s_ro[1], s_ex[1])
    # with no callback the default `T` stays what the target makes it
    w: tuple[int64, float] = create()
    print("cb dest default", w[0])
    optional_dests(q)
    # a union member that is not None raises `T`
    u_ro: list[readonly[P]] | int32 = make(area_ro)  # tpyc: ok
    u_ex: list[readonly[P]] | int32 = make(area_ex)  # tpyc: ok
    print("cb dest union", isinstance(u_ro, list), isinstance(u_ex, list))
    # two union members agreeing on `readonly[P]` raise `T` together
    a_ro: tuple[Callable[[readonly[P]], int32], int32] | tuple[Callable[[readonly[P]], int32], int64] = pair_i32(area_ro)  # tpyc: ok
    a_ex: tuple[Callable[[readonly[P]], int32], int32] | tuple[Callable[[readonly[P]], int32], int64] = pair_i32(area_ex)  # tpyc: ok
    # a union of tuples cannot be read yet (BUGS.md#assign-narrowed-union-read)
    print("cb dest agreeing arms", 1)
    # members disagreeing on the readonly leave `T = P`
    x_ro: tuple[Callable[[P], int32], int32] | tuple[Callable[[readonly[P]], int32], int32] = pair_i32(area_ro)  # tpyc: ok
    x_ex: tuple[Callable[[P], int32], int32] | tuple[Callable[[readonly[P]], int32], int32] = pair_i32(area_ex)  # tpyc: ok
    # a union of tuples cannot be read yet (BUGS.md#assign-narrowed-union-read)
    print("cb dest disagreeing arms", 7)
    # only the readonly member raises; the `Q` member binds nothing
    b_ro: list[Q] | list[readonly[P]] = make(area_ro)  # tpyc: ok
    b_ex: list[Q] | list[readonly[P]] = make(area_ex)  # tpyc: ok
    print("cb dest two lists", not b_ro, not b_ex)
    # two callbacks into one tuple target raise their own parameters
    t: tuple[Callable[[readonly[P]], int32], Callable[[readonly[Q]], int32]] = both(area_ro, read_q)  # tpyc: ok
    print("cb dest two callbacks", t[0](P(5)), t[1](Q(5)))
    # a readonly container parameter takes the list either spelling builds;
    # it is empty, as `make` has no `T` to store
    print("cb dest sink", sink_ro(make(area_ro)), sink_ex(make(area_ro)),
          sink_ro(make(area_ex)), sink_ex(make(area_ex)))  # tpyc: ok
    asyncio.run(no_await_hint(300.7))
    # a tuple assignment's declared target does not type its value
    r: int8 = 0
    r, n = round(300.7) // 10, 2
    print("cb dest unpacked", r, n)
