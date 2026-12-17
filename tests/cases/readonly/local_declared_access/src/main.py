# A local declared `readonly[...]` holds readonly, mutable and fresh values
# and reads later writes through them (LANGUAGE_FEATURES "Readonly locals").
from typing import Optional

from tpy import readonly

from fixtures import A, find
import part_alias
import part_async
import part_binders
import part_fields
import part_frames
import part_holes
import part_positions
import part_shapes


def show(p: readonly[A] | None) -> None:
    print("show", p.n if p is not None else -1)


def main() -> None:
    m = A(1)
    ro = A(2)
    # plain: a mutable value bound to a readonly local aliases it.
    r: readonly[A] = m  # tpyc: ok
    m.n = 10
    print("plain", r.n)
    # optional: a readonly value into the readonly Optional spelling.
    q: readonly[A] | None = ro  # tpyc: ok
    ro.n = 20
    print("optional", q.n if q is not None else -1)
    # typing spelling: `Optional[readonly[A]]` is `readonly[A] | None`.
    o: Optional[readonly[A]] = m  # tpyc: ok
    m.n = 11
    show(o)
    # fresh: the local points into storage of its own.
    f: readonly[A] | None = A(3)  # tpyc: ok
    print("fresh", f.n if f is not None else -1)
    xs = [A(4)]
    mixed(ro, xs, True)
    mixed(ro, xs, False)
    mixed_rev(ro, xs, True)
    mixed_rev(ro, xs, False)
    part_binders.main()
    part_shapes.main()
    part_holes.main()
    part_frames.main()
    part_positions.main()
    part_alias.main()
    part_fields.main()
    part_async.main()


# mixed arms: readonly and mutable Optional sources into one declared slot.
def mixed(ro: readonly[A], xs: list[A], c: bool) -> None:
    s: readonly[A] | None = None
    if c:
        s = ro  # tpyc: ok
    else:
        s = find(xs)  # tpyc: ok
    xs[0].n += 100
    print("mixed", s.n if s is not None else -1)


# mixed arms, declaration in the second arm.
def mixed_rev(ro: readonly[A], xs: list[A], c: bool) -> None:
    if c:
        s = find(xs)
    else:
        s: readonly[A] | None = ro  # tpyc: ok
    xs[0].n += 1
    print("mixed_rev", s.n if s is not None else -1)


# module level: a declared readonly global aliases a mutable one (the warning
# names a loop that is not there: BUGS.md#module-level-escape-warning-names-a-loop).
g = A(1)
h: readonly[A] = g  # tpyc: warning(/'h' will not keep the object/)
g.n += 1
print("module", h.n)
main()
