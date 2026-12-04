# A `_` in a local's annotation takes the type the value gives it there:
# each declaration compiles as its spelled twin, printed beside it.
from tpy import Array, Own, int32, int64
from tplib.box import Box

import part_binders
import part_callables
import part_module
import part_partial
import part_positions
import part_resolve
import part_twins
import part_underscore
import part_view_sources
import part_views


# A hole bound to the enclosing `T` is `T`, as `xs: list[T] = [x]` is.
def wrap[T](x: T) -> Own[list[T]]:
    xs: list[_] = [x]  # tpyc: type(/list\[T\]/) warning(/may copy T/)
    return xs


def wrap_spelled[T](x: T) -> Own[list[T]]:
    xs: list[T] = [x]  # tpyc: warning(/may copy T/)
    return xs


def main() -> None:
    # list: fixed at list[int32]; the alias sees the append.
    xs: list[_] = [1, 2]  # tpyc: type(/list\[int32\]/)
    alias = xs
    xs.append(3)
    xs_t: list[int32] = [1, 2]
    xs_t.append(3)
    print("list:", alias, xs_t)

    d: dict[str, _] = {"a": 1.5}  # tpyc: type(/dict\[str, float\]/)
    d["b"] = 2.5
    d_t: dict[str, float] = {"a": 1.5}
    d_t["b"] = 2.5
    print("dict:", d, d_t)

    # The spelled int64 types the second element: no BigInt warning.
    t: tuple[_, int64] = (1, 5000000000)  # tpyc: ok type(/tuple\[int32, int64\]/)
    t_t: tuple[int32, int64] = (1, 5000000000)
    print("tuple:", t[0], t[1], t_t[0], t_t[1])

    b: Box[_] = Box(3)  # tpyc: type(/Box\[int32\]/)
    b_t: Box[int32] = Box(3)
    print("box:", b.get(), b_t.get())

    o: _ | None = 3  # tpyc: type(/int32 \| None/)
    o_t: int32 | None = 3
    o = None
    print("optional:", o, o_t)

    # Whole `_`: exactly `x: int32 = 5`, so a later int64 narrows (checked).
    n64: int64 = 7
    x: _ = 5  # tpyc: type(int32)
    x = n64
    x_t: int32 = 5
    x_t = n64
    print("whole:", x, x_t)

    print("generic:", wrap(4), wrap_spelled(4))

    # INT slot: the length comes from the value.
    src: Array[int32, 3] = [1, 2, 3]
    a: Array[int32, _] = src  # tpyc: type(/Array\[int32, 3\]/)
    a[0] = 9
    print("array:", a[0], src[0], len(a))

    part_positions.main()
    part_module.main()
    part_twins.main()
    part_partial.main()
    part_binders.main()
    part_callables.main()
    part_underscore.main()
    part_resolve.main()
    part_views.main()
    part_view_sources.main()


main()
