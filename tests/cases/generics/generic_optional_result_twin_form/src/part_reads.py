# The caller's reads of a generic `T | None` result, and `dict.get`, whose
# stub declares `-> V | None`: a value copy at a value instantiation (CPython's
# answer once the source changes), the alias at a class; and the truth of a
# value Optional over bytes and scalars.
from typing import Callable
from tpy import int32
from fixtures import C, opt, nothing, show


def first[T](xs: list[T]) -> T | None:
    if len(xs) == 0:
        return None
    return xs[0]


def outer[U](xs: list[U]) -> U | None:
    y = first(xs)
    return y


def capture[T](x: T) -> Callable[[], bool]:
    p = opt(x)

    def has() -> bool:
        return p is not None  # a captured trait local: no copy warning  # tpyc: ok
    return has


def in_body[T](x: T) -> str:
    # a generic body's reads: a call result tested whole, a trait local
    # tested, narrowed and tested again after it is emptied
    p = opt(x)
    s = f"{opt(x) is None} {nothing(x) is not None} {p is not None}"
    if p is not None:
        s += " narrowed"
    p = nothing(x)
    return s + f" {p is None}"


def show_c(tag: str, o: bool | None) -> None:
    if o is None:
        print(tag, "none")
    else:
        print(tag, "some", o)


def reads() -> None:
    # is None of a name and of a call result, narrowed attr, pass, rebind
    r = opt(3)
    print("reads is", r is None, opt(3) is None, nothing(3) is None)
    rb = opt(False)
    print("reads b", rb is None, rb, nothing(False))
    show("reads show", opt(4))
    show("reads showb", opt(False))
    show("reads shown", nothing(False))
    r = nothing(5)
    print("reads rebind", r)
    r = opt(6)
    print("reads rebind2", r)
    c = C(1)
    rc = opt(c)
    if rc is not None:
        rc.n = 7
        print("reads attr", rc.n, c.n)
    xs = [1, 2]
    y = first(xs)  # a copy of the element
    xs[0] = 9
    print("reads first", y)
    xs.clear()
    print("reads empty", first(xs))
    cs = [C(1)]
    yc = first(cs)  # an alias of the element
    cs[0].n = 8
    if yc is not None:
        print("reads firstc", yc.n)
    empty: list[bool] = []
    print("reads outer", outer([9]), outer([False]), outer(empty))
    print("reads cap", capture(3)(), capture(False)(), capture(c)())
    print("reads body", in_body(3), "|", in_body(False), "|", in_body(c))


def dict_get() -> None:
    # dict.get: a value copy at a value V, the alias at a class
    d = {"a": 1}
    x = d.get("a")
    d["a"] = 7
    print("dict i", x, d.get("zz"))
    db = {"a": False}
    show("dict b", db.get("a"))
    show("dict bn", db.get("zz"))
    show_c("dict cb", db.get("a"))  # the concrete twin's parameter
    show_c("dict cbn", db.get("zz"))
    ds = {"a": "s"}
    vs = ds.get("a")
    ds["a"] = "t"
    print("dict s", vs)
    if ds.get("q") is None:
        print("dict sn none")
    dc = {"a": C(1)}
    vc = dc.get("a")
    if vc is not None:
        vc.n = 5
    print("dict c", dc["a"].n)


def dict_truth() -> None:
    d = {"a": b"", "b": b"x"}
    if d.get("a"):  # an engaged empty bytes payload is falsy  # tpyc: ok
        print("truth a")
    if d.get("zz"):
        print("truth zz")
    if d.get("b"):  # tpyc: ok
        print("truth b")
    if not d.get("a"):  # tpyc: ok
        print("truth a empty")
    show("truth show", d.get("b"))


def param_truth(b: bytes | None) -> str:
    # a `bytes | None` parameter, the view optional
    return "t" if b else "f"  # tpyc: warning(/Truthiness check on optional value/)


def result_truth() -> None:
    # a generic `T | None` result tested for truth at each payload kind
    print("truth scalar", "t" if opt(0) else "f", "t" if opt(3) else "f",
          "t" if opt(False) else "f")  # tpyc: ok
    print("truth bytes", "t" if opt(b"") else "f",
          "t" if opt(b"x") else "f")  # tpyc: ok


def main() -> None:
    reads()
    dict_get()
    dict_truth()
    result_truth()
    print("truth param", param_truth(b""), param_truth(b"x"), param_truth(None))
