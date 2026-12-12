# A readonly argument lands at every parameter readonly by declaration --
# `@readonly` on the callee or the parameter spelled `readonly[...]` -- the
# same way: each section passes a readonly parameter on to both spellings
# and prints both. A reference argument is passed twice and the callee
# prints whether both parameters are the one object (`is`), so a copy at
# the call shows as `False`; the caller then mutates it and calls again.
import part_frames
import part_iterables
import part_members
import part_packs
import part_shapes
from fixtures import HasW, P
from tpy import readonly, int32, ReferenceType


# Protocol parameter.
@readonly
def proto_ro(p: HasW, q: P) -> str:
    return f"{p.width()} {p.same(q)}"


def proto_ex(p: readonly[HasW], q: readonly[P]) -> str:
    return f"{p.width()} {p.same(q)}"


@readonly
def proto_pass(p: P) -> str:
    return f"{proto_ro(p, p)} {proto_ex(p, p)}"  # tpyc: ok


# Type-parameter parameter.
@readonly
def same_ro[T: ReferenceType](a: T, b: T) -> bool:
    return a is b


def same_ex[T: ReferenceType](a: readonly[T], b: readonly[T]) -> bool:
    return a is b


@readonly
def tparam_pass(p: P) -> str:
    return f"{same_ro(p, p)} {same_ex(p, p)}"  # tpyc: ok


# Optional parameter.
@readonly
def opt_ro(p: P | None, q: P | None) -> str:
    return f"{p.w if p is not None else -1} {p is q}"


def opt_ex(p: readonly[P | None], q: readonly[P | None]) -> str:
    return f"{p.w if p is not None else -1} {p is q}"


@readonly
def opt_pass(p: P | None) -> str:
    return f"{opt_ro(p, p)} {opt_ex(p, p)}"  # tpyc: ok


# Union parameter.
@readonly
def union_ro(x: P | int32, y: P | int32) -> str:
    if isinstance(x, P) and isinstance(y, P):
        return f"{x.w} {x is y}"
    return "int"


def union_ex(x: readonly[P | int32], y: readonly[P | int32]) -> str:
    if isinstance(x, P) and isinstance(y, P):
        return f"{x.w} {x is y}"
    return "int"


@readonly
def union_pass(x: P | int32) -> str:
    return f"{union_ro(x, x)} {union_ex(x, x)}"  # tpyc: ok


# A readonly name narrowed by isinstance() keeps its readonly at the call.
@readonly
def narrow_pass(x: P | int32) -> str:
    if isinstance(x, P):
        return f"{proto_ro(x, x)} {proto_ex(x, x)}"  # tpyc: ok
    return "int"


def main() -> None:
    p = P(3)
    u: P | int32 = p
    for _ in range(2):
        print("protocol", proto_pass(p))
        print("type param", tparam_pass(p))
        print("optional", opt_pass(p), opt_pass(None))
        print("union", union_pass(u))
        print("narrowed", narrow_pass(u))
        p.w += 5
    part_packs.main()
    part_members.main()
    part_shapes.main()
    part_frames.main()
    part_iterables.main()


main()
