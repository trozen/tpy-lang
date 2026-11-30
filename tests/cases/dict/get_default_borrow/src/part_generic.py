# dict.get(key, default) in generic bodies.
from typing import Callable
from tpy import int32, Own
from fixtures import P


# generic body: the result is a copy at every V (a value V as before; a
# class V copied, warned), so it returns as Own[V]; read only, since CPython
# would alias the stored value
def generic[K, V](d: dict[K, V], k: K, dflt: V) -> Own[V]:
    return d.get(k, dflt)  # tpyc: warning(/may copy V into owned storage/)


def generic_use(d: dict[str, P], fb: P) -> None:
    c = {"a": 1}
    print("generic", generic(c, "a", 0), generic(c, "z", 7),
          generic(d, "zz", fb).n)


# generic body over `V | None` values: the result is the by-value optional,
# a copy at every V (warned); read only, since CPython would alias it. The
# default is the stored entry under `fk`, which the call names by its
# `str` key rather than passing it as a `V | None` value.
def generic_opt[V](d: dict[str, V | None], k: str, fk: str,
                   read: Callable[[V], int32]) -> int32:
    dflt = d[fk]
    m = d.get("q", dflt)  # tpyc: warning(/may copy V \| None into local 'm'/)
    # reseated: the second by-value optional replaces the first
    m = d.get(k, dflt)  # tpyc: warning(/may copy V \| None into local 'm'/)
    # a `None` literal default is the empty optional
    w = d.get("zz", None)  # tpyc: warning(/may copy V \| None into local 'w'/)
    if w is not None:
        return -2
    if m is None:
        return -1
    return read(m)


def read_int(v: int32) -> int32:
    return v


def read_p(p: P) -> int32:
    return p.n


def generic_opt_use() -> None:
    c: dict[str, int32 | None] = {"a": 1, "n": None, "s": 7}
    print("generic_opt int", generic_opt(c, "a", "n", read_int),
          generic_opt(c, "z", "s", read_int), generic_opt(c, "z", "n", read_int))
    po: dict[str, P | None] = {"a": P(4), "n": None, "s": P(6)}
    print("generic_opt P", generic_opt(po, "a", "n", read_p),
          generic_opt(po, "z", "s", read_p), generic_opt(po, "z", "n", read_p))
