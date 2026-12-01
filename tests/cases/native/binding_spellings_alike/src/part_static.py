# A static binding of a native record, every spelling, same-module and
# module-qualified: `Vec2::zero()` / `::zero_free()` / its template. An
# unnamed free-function binding is its own C++ name, beside a TPy function
# of the same name, and takes a narrowed Optional receiver dereferenced.
import vec_lib
from tpy import int32
from vec_lib import GOps, Ops, Vec2


def take_plain(x: int32) -> int32:
    return -1


def has_through(o: Ops | None) -> bool:
    if o is not None:
        return o.ops_has(3)  # tpyc: ok
    return False


def main() -> None:
    # same module (the class imported by name)
    a = Vec2.zero()  # tpyc: ok
    a2 = Vec2.zero_bare()  # tpyc: ok
    b = Vec2.zero_named()  # tpyc: ok
    c = Vec2.zero_fn()  # tpyc: ok
    d = Vec2.zero_tmpl()  # tpyc: ok
    print("static:", a.x, a2.x, b.x, c.x, d.x)
    # module-qualified
    e = vec_lib.Vec2.zero()  # tpyc: ok
    e2 = vec_lib.Vec2.zero_bare()  # tpyc: ok
    f = vec_lib.Vec2.zero_named()  # tpyc: ok
    g = vec_lib.Vec2.zero_fn()  # tpyc: ok
    h = vec_lib.Vec2.zero_tmpl()  # tpyc: ok
    print("static: qualified", e.y, e2.y, f.y, g.y, h.y)
    # generic statics, same-module and module-qualified
    print("static: generic", GOps.twice_fn(3), GOps.twice(4), GOps.twice_tmpl(5))  # tpyc: ok
    print("static: generic qualified", vec_lib.GOps.twice_fn(3),  # tpyc: ok
          vec_lib.GOps.twice(4), vec_lib.GOps.twice_tmpl(5))
    # the binding, not the same-named TPy function
    print("static: unnamed free", Ops.take_plain(6), vec_lib.Ops.take_plain(7),  # tpyc: ok
          take_plain(8), has_through(Ops()))
