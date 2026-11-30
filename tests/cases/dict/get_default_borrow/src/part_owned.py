# dict.get(key, default) into owned element slots.
from tpy import copy, int32, readonly
from fixtures import K, P, W


# Owned element slots: each holds a warned copy of the stored value or the
# default, as master did; the sections only read through the element, since
# CPython would alias it.
def owned_elements(d: dict[str, P], fb: P) -> None:
    # tuple literal: owned slot, a warned copy, as master
    t = (d.get("a", fb), 1)  # tpyc: warning(/copies P into owned storage \(tuple element 0\)/)
    print("own_tuple", t[0].n, t[1])
    # list literal: owned slot, a warned copy, as master
    xs = [d.get("zz", fb)]  # tpyc: warning(/copies P into owned storage/)
    print("own_list", xs[0].n)
    # dict literal value: owned slot, a warned copy, as master
    dl = {"q": d.get("a", fb)}  # tpyc: warning(/copies P into owned storage/)
    print("own_dict", dl["q"].n)
    # list comprehension: owned slot, a warned copy, as master
    lc = [d.get(k, fb) for k in ["a", "zz"]]  # tpyc: warning(/copies P into owned storage/)
    print("own_comp", lc[0].n, lc[1].n)
    # dict-comprehension value with a temporary default: owned slot, a warned
    # copy, as master -- taken inside the element's own statement, before the
    # temporary dies
    dc = {k: d.get(k, P(0)) for k in ["a", "zz"]}  # tpyc: warning(/copies P into owned storage/)
    print("own_dcomp", dc["a"].n, dc["zz"].n)
    # dict item store: owned slot, a warned copy, as the free twin
    st: dict[str, P] = {}
    st["k"] = d.get("zz", fb)  # tpyc: warning(/copies P into container/)
    print("own_setitem", st["k"].n)
    # tuple member of a list literal / dict literal value: owned slot, a
    # warned copy, as master
    tl = [(d.get("a", fb), 1)]  # tpyc: warning(/copies P into owned storage \(tuple element 0\)/)
    td = {"q": (d.get("zz", fb), 2)}  # tpyc: warning(/copies P into owned storage \(tuple element 0\)/)
    t0 = tl[0]
    t1 = td["q"]
    print("own_tuple_member", t0[0].n, t0[1], t1[0].n, t1[1])
    # copy() acknowledges the same copy: silent
    ack = [copy(d.get(k, fb)) for k in ["a", "zz"]]  # tpyc: ok
    print("own_ack", ack[0].n, ack[1].n)


# Owned element slots over a list-valued dict: the element holds a warned
# copy of the stored list or the default list, as master; read only, since
# CPython would alias it.
def owned_list_values() -> None:
    dl: dict[str, list[int32]] = {"a": [1]}
    lfb: list[int32] = [7, 8]
    # list literal: owned slot, a warned copy, as master
    ll = [dl.get("a", lfb)]  # tpyc: warning(/copies list\[int32\] into owned storage/)
    print("own_lv_list", len(ll[0]))
    # list comprehension: owned slot, a warned copy, as master
    lc = [dl.get(k, lfb) for k in ["a", "zz"]]  # tpyc: warning(/copies list\[int32\] into owned storage/)
    print("own_lv_comp", len(lc[0]), len(lc[1]))
    # dict-comprehension value: owned slot, a warned copy, as master
    dc = {k: dl.get(k, lfb) for k in ["a", "zz"]}  # tpyc: warning(/copies list\[int32\] into owned storage/)
    print("own_lv_dcomp", len(dc["a"]), len(dc["zz"]))
    # dict item store: owned slot, a warned copy, as master
    st: dict[str, list[int32]] = {}
    st["k"] = dl.get("zz", lfb)  # tpyc: warning(/copies list\[int32\] into container/)
    print("own_lv_setitem", len(st["k"]))


# an Optional element slot: owned, a warned copy, as master; read only
def owned_optional(d: dict[str, P], fb: P) -> None:
    xs: list[P | None] = [d.get("a", fb), None]  # tpyc: warning(/copies P into owned storage/)
    x = xs[0]
    if x is not None:
        print("own_opt", x.n, xs[1] is None)


# a reseated tuple local over BOUND results (the spelling the in-place
# `t = (d.get(..), 1)` refusal asks for): it refers to the stored value, then
# to the default, and a write through the second element reaches fb
def reseated_tuple(d: dict[str, P], fb: P) -> None:
    x = d.get("a", fb)  # tpyc: ok
    t = (x, 1)
    print("reseat_hit", t[0].n, t[1])
    y = d.get("zz", fb)  # tpyc: ok
    t = (y, 0)  # tpyc: ok
    t[0].n += 100
    print("reseat_miss", t[0].n, t[1], fb.n)


# set literal: owned slot, a warned copy, as master
def owned_set() -> None:
    kd = {"a": K(1)}
    kfb = K(2)
    s = {kd.get("a", kfb), kd.get("zz", kfb)}  # tpyc: warning(/copies K into owned storage/)
    print("own_set", len(s))


# Empty containers take their element type from the first store: an owned
# slot, never a reference to what the call handed back. Each store is a
# warned copy, as master; read only, since CPython would alias it.
def owned_empty(d: dict[str, P], fb: P, wd: dict[str, W]) -> None:
    # first item store of a TEMPORARY default: the dict holds a copy, still
    # intact after an unrelated allocation reuses the temporary's storage
    e = {}
    e["k"] = wd.get("zz", W(3))  # tpyc: warning(/copies W into container/)
    junk = [W(77), W(88)]
    print("own_empty_temp", e["k"].n, e["k"].pad, len(junk))
    # a second store after the first, of a fresh value and over the first key
    e["j"] = W(4)  # tpyc: ok
    e["k"] = W(7)  # tpyc: ok
    print("own_empty_second", e["k"].n, e["j"].n)
    # one store of a stored value or a named default: a copy, as the warning says
    h = {}
    h["k"] = d.get("a", fb)  # tpyc: warning(/copies P into container/)
    print("own_empty_hit", h["k"].n)
    # empty list + append
    xs = []
    xs.append(d.get("zz", fb))  # tpyc: warning(/copies P into owned storage/)
    print("own_empty_append", xs[0].n)
    # empty set + add
    kd = {"a": K(1)}
    s = set()
    s.add(kd.get("a", K(2)))  # tpyc: warning(/copies K into owned storage/)
    s.add(K(3))
    print("own_empty_add", len(s))


# bound from a temporary default, then stored: the local owns its copy (warned
# once, at the binding) and each store moves it, as any owned local's last use
def bound_then_stored(d: dict[str, P]) -> None:
    a = d.get("zz", P(3))  # tpyc: warning(/copies P into local 'a'/)
    e = {"x": P(0)}
    e["k"] = a  # tpyc: ok
    b = d.get("zz", P(4))  # tpyc: warning(/copies P into local 'b'/)
    xs = [P(0)]
    xs.append(b)  # tpyc: ok
    print("bound_stored", e["k"].n, xs[1].n)


# readonly sources: a container owns its copy, so the element is writable
# and the readonly source is untouched (the write goes to the copy)
def ro_copy(d: readonly[dict[str, P]], a: readonly[P]) -> None:
    xs = []
    xs.append(d.get("zz", P(4)))  # tpyc: warning(/copies .*P.* into owned storage/)
    xs[0].n = 9
    ys = [a]  # tpyc: warning(/copies P into owned storage/)
    ys[0].n = 8
    print("ro_copy", xs[0].n, ys[0].n)
