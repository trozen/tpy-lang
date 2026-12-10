# A generic callable's open result takes its def twin's form per instantiation;
# a `T` that form cannot spell is refused at the instantiating call.
from typing import Callable
from tpy import Fn, int32


class Rec:
    def __init__(self, n: int32) -> None:
        self.n = n


def tag(t: tuple[Rec, int32]) -> tuple[Rec, int32] | None:
    return t


def pick(r: Rec) -> Rec | None:
    return r


def pair_opt(r: Rec) -> tuple[Rec | None, int32]:
    return (r, 1)


def run[T](f: Callable[[T], T | None], x: T) -> None:
    print(f(x) is None)


def apply_bare[T, U](g: Callable[[T], U], x: T) -> U:
    return g(x)


def run_list[T](fs: list[Callable[[T], T | None]], x: T) -> None:
    print(fs[0](x) is None)


class Holder[T]:
    f: Callable[[T], T | None] | None

    def __init__(self) -> None:
        self.f = None


def first[T](f: Callable[[Rec], tuple[T, int32]], r: Rec) -> None:
    a, b = f(r)
    print(b)


def count[T](xs: list[T], f: Fn[[int32], T | None]) -> int32:
    return len(xs)


def local_cb[T](x: T) -> None:
    cb: Callable[[Rec], T | None] = lambda q: x
    print(cb(Rec(1)) is None)


def main() -> None:
    t = (Rec(1), 2)
    r = Rec(3)
    # The trait form `opt_val_or_ptr_t<T>` cannot spell the twin's
    # borrow tuple (BUGS.md#runtime-value-type-disagrees).
    run(tag, t)  # tpyc: error(/'run' does not yet support `T = tuple\[Rec, int32\]` for its `T \| None` parameter 'f' result/)
    # A bare `U` is `val_or_ref_t<U>`, which cannot hand back the twin's
    # `Rec*`.
    apply_bare(pick, r)  # tpyc: error(/'apply_bare' does not yet support `U = Rec \| None` for its `U` parameter 'g' result/)
    # A callable nested in a list parameter is checked as a bare one.
    run_list([tag], t)  # tpyc: error(/'run_list' does not yet support `T = tuple\[Rec, int32\]` for its `T \| None` parameter 'fs' result/)
    # A callable in a class field is checked where the class is formed.
    Holder[tuple[Rec, int32]]()  # tpyc: error(/'Holder' does not yet support `T = tuple\[Rec, int32\]` for its `T \| None` field 'f' result/)
    # Inside a tuple an Optional `T` is the runtime's pointer to an
    # `std::optional`, not the twin's `Rec*`.
    first(pair_opt, r)  # tpyc: error(/'first' does not yet support `T = Rec \| None` for its `tuple\[T, int32\]` parameter 'f' result/)
    # A collapsing `T` is refused whether or not the body calls the
    # callable: its signature already spells the collapsed form.
    xs: list[int32 | None] = [5]
    count(xs, lambda n: xs[0])  # tpyc: error(/'count' does not yet support `T = int32 \| None` for its `T \| None` parameter 'f' result/)
    # A callable bound to a local is checked as a parameter is.
    v: int32 | str = 1
    local_cb(v)  # tpyc: error(/'local_cb' does not yet support `T = int32 \| str` for its `T \| None` local 'cb' result/)


main()
