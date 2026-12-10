# A pointer-family local reassigned from a source another local form already
# takes re-points at the object CPython binds (mutations show through).
from tpy import int32, copy
from fixtures import A, Holder, P, make_opt, pick, show
import part_frames
import part_frames_async
import part_frames_more
import part_frames_more_async
import part_sources
import part_walrus


def function_lvalue(h: Holder) -> None:
    # free function: a stored Optional, lifted (no storage of its own)
    z = make_opt(3)
    z = h.o  # tpyc: ok
    if z is not None:
        z.n = 99
    print("function", show(h.o))


class Runner:
    k: int32

    def __init__(self) -> None:
        self.k = 5

    def ctor(self) -> None:
        # method: a constructor, into the write's own storage
        z = make_opt(3)
        w = z
        z = A(self.k)  # tpyc: ok
        print("method", show(z), show(w))


def branch_borrow(h: Holder, c: bool) -> None:
    # branch: a borrowing call, a pointer copy
    z = make_opt(3)
    if c:
        z = pick(h)  # tpyc: ok
    if z is not None:
        z.n = 7
    print("branch", show(h.o))


def loop_select(c: bool) -> None:
    # loop: a fresh select into an Optional local, a new object each pass
    x: A | None = A(1)
    y = x
    for i in range(2):
        x = A(5 + i) if c else A(0)  # tpyc: ok
        if x is not None:
            x.n += 10
    print("loop", show(x), show(y))


def comprehension() -> None:
    # function: a comprehension into an Optional list local
    xs: list[int32] | None = [1]
    ys = xs
    xs = [i * 2 for i in range(3)]  # tpyc: ok
    if xs is not None:
        xs.append(9)
    print("comprehension", -1 if xs is None else len(xs),
          -1 if ys is None else len(ys))


class Q:
    def __init__(self, s: str) -> None:
        self.s = s


def union_copy(src: P) -> None:
    # function: copy() into a union local with a slot of its own, as the
    # Optional local takes it (a new object: the source keeps its value)
    u: P | Q = P(1)
    u = copy(src)  # tpyc: ok
    if isinstance(u, P):
        u.n += 10
        print("union copy", u.n, src.n)


def main() -> None:
    h = Holder(1)
    function_lvalue(h)
    Runner().ctor()
    branch_borrow(h, True)
    loop_select(True)
    loop_select(False)
    comprehension()
    union_copy(P(6))
    part_walrus.main()
    part_sources.main()
    part_frames.main()
    part_frames_async.main()
    part_frames_more.main()
    part_frames_more_async.main()


main()
