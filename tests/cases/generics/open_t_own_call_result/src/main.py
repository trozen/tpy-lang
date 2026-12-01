# A call's result handed to an owned parameter at an open `T` (`out.append(f(x))`
# in a generic) is taken as each concrete twin takes it: a fresh result passes
# without a re-materializing move, a borrowed one is copied (warned). Copying a
# borrowed result into the owned slot is the intended, warned semantics.
from tpy import Array, Fn, Own, int32


class P:
    n: int32
    arr: Array[int32, 64]

    def __init__(self, n: int32) -> None:
        self.n = n
        self.arr = Array[int32, 64]()


def mk(n: int32) -> Own[P]:
    return P(n)


def first(xs: list[P]) -> P:
    return xs[0]


def mk_s(n: int32) -> str:
    return "s" + str(n)


def mk_l(n: int32) -> Own[list[int32]]:
    return [n, n]


def put[V](out: list[V], v: Own[V]) -> None:
    out.append(v)


def fill[T, U](f: Fn[[T], U], x: T, out: list[U]) -> None:
    # The subject: a call result at the binding's and the TPy callee's `Own[U]`.
    out.append(f(x))  # tpyc: warning(/may copy U/)
    put(out, f(x))  # tpyc: warning(/may copy U/)


def fill_fresh(f: Fn[[int32], Own[P]], x: int32, out: list[P]) -> None:
    # Concrete twin of `fill` at `U = Own[P]`.
    out.append(f(x))  # tpyc: ok
    put(out, f(x))  # tpyc: ok


def fill_borrow(f: Fn[[list[P]], P], x: list[P], out: list[P]) -> None:
    # Concrete twin of `fill` at `U = P`: the borrowed result is copied.
    out.append(f(x))  # tpyc: warning(/copies P/)
    put(out, f(x))  # tpyc: warning(/copies P/)


def generic_borrow(f: Fn[[list[P]], P], x: list[P], out: list[P]) -> None:
    fill(f, x, out)


def front[T, U](f: Fn[[T], U], x: T, out: list[U]) -> None:
    # The same call result at `insert`'s owned element.
    out.insert(0, f(x))  # tpyc: warning(/may copy U/)


def keep[T, U](f: Fn[[T], U], x: T, d: dict[str, U]) -> None:
    # The same call result at `setdefault`'s owned default.
    d.setdefault(str(len(d)), f(x))  # tpyc: warning(/may copy U/)


def keep_s(f: Fn[[int32], str], x: int32, d: dict[str, str]) -> None:
    # Concrete twin of `keep` at `U = str`.
    d.setdefault(str(len(d)), f(x))  # tpyc: ok


def main() -> None:
    out: list[P] = []
    fill(mk, 1, out)
    print("generic_fresh:", len(out), out[1].n)
    fill_fresh(mk, 2, out)
    print("concrete_fresh:", len(out), out[3].n)
    src = [P(7)]
    generic_borrow(first, src, out)
    print("generic_borrow:", len(out), out[5].n)
    fill_borrow(first, src, out)
    print("concrete_borrow:", len(out), out[7].n)
    names: list[str] = []
    fill(mk_s, 3, names)
    print("generic_str:", names)
    lists: list[list[int32]] = []
    # a fresh `list[int32]` result at the open `U`
    fill(mk_l, 6, lists)
    print("generic_list:", lists)
    front(mk, 8, out)
    print("insert_fresh:", len(out), out[0].n)
    front(mk_l, 9, lists)
    print("insert_list:", lists)
    sd: dict[str, str] = {}
    keep(mk_s, 4, sd)
    keep_s(mk_s, 5, sd)
    print("setdefault_str:", sd)


main()
