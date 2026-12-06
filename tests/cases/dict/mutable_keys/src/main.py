# A mutable dict / set lends its keys mutably, as CPython does, through every
# way of iterating it; the container stays usable after the loop.
from __future__ import annotations
from fixtures import K, tag_it, tags
import part_readonly
import part_stored_hash


def main() -> None:
    d = {K(1, 0): "a", K(2, 0): "b"}
    # dict iteration: a writing method on the key
    for k in d:
        k.bump()  # tpyc: ok
    print("dict iter", tags(d), len(d))
    # keys(): the same keys
    for k in d.keys():
        k.bump()  # tpyc: ok
    print("keys", tags(d))
    # items(): the key half of each pair, passed to a plain parameter
    for k, v in d.items():
        print("items", v, tag_it(k))  # tpyc: ok
    # explicit __iter__ / next: the step is the stored key
    it = d.__iter__()
    try:
        first = next(it)
        first.bump()  # tpyc: ok
    except StopIteration:
        pass
    print("next", tags(d))
    # a key whose written field is not hashed is still found
    print("lookup", d[K(1, 0)], K(2, 0) in d)

    s = {K(3, 0), K(4, 0)}
    # set iteration: a writing method on the element
    for e in s:
        e.bump()  # tpyc: ok
    print("set iter", sorted([e.tag for e in s]), len(s), K(3, 0) in s)
    # comprehension over the keys
    print("comp", sorted([k.val() for k in s]), [k.val() for k in d])
    # map / filter callbacks receive the stored key
    print("map", list(map(tag_it, d)))
    for k in filter(lambda k: tag_it(k) > 32, d):
        print("filter", k.n, k.tag)
    print("after", tags(d))

    # A key changed in a HASHED field: neither its old nor its new value
    # finds it, and the dict and set stay sound.
    h = {K(5, 0): "x", K(6, 0): "y"}
    for k in h:
        if k.n == 5:
            k.n = 99  # tpyc: ok
    print("hashed", K(5, 0) in h, K(99, 0) in h, h.pop(K(5, 0), "none"), len(h))
    print("hashed pop", h.pop(K(6, 0)), len(h), K(6, 0) in h)
    hs = {K(7, 0)}
    for e in hs:
        e.n = 70  # tpyc: ok
    hs.discard(K(7, 0))
    print("hashed set", K(7, 0) in hs, K(70, 0) in hs, len(hs))
    print("hashed set pop", hs.pop().n, len(hs))
    hs.discard(K(70, 0))
    print("hashed set after", len(hs), K(70, 0) in hs)

    part_readonly.main()
    part_stored_hash.main()


main()
