# Receivers other than one narrowed Optional link: two plain links
# (`t.h.m.q`), three links with a narrowed one (`x.t.h.o.q`) and a generic
# link (`g.g: GMid[int32]`, leaf `n: T | None`); a list leaf.
from fixtures import Top, Root, GHolder


def two_links(t: Top) -> None:
    print("two_links", t.h.m.q is not None, t.h.m.n)  # tpyc: ok
    if t.h.m.q:  # tpyc: ok
        print("two_links truthy", t.h.m.q.v)
    q = t.h.m.q  # tpyc: ok
    if q is not None:
        q.v = 21
    r = t.h.m.r  # tpyc: ok
    r.v = 29
    if (w := t.h.m.q) is not None:  # tpyc: ok
        w.v += 1
    if t.h.m.q is not None:
        print("two_links", t.h.m.q.v, t.h.m.r.v)


def list_leaf(t: Top) -> None:
    # A list leaf binds as a reference into the field, so the append shows
    # through the owner -- through plain links and a narrowed one.
    ys = t.h.m.ys  # tpyc: ok
    ys.append(2)
    assert t.h.o is not None
    zs = t.h.o.ys  # tpyc: ok
    zs.append(3)
    print("list_leaf", t.h.m.ys[1], len(t.h.o.ys), t.h.o.ys[1])


def three_links(x: Root) -> None:
    if x.t.h.o is not None:
        print("three_links", x.t.h.o.q is not None, x.t.h.o.n)  # tpyc: ok
        q = x.t.h.o.q  # tpyc: ok
        if q is not None:
            q.v = 31
        if x.t.h.o.q is not None:
            # The leaf narrowed through three links binds as the payload.
            p = x.t.h.o.q  # tpyc: ok
            p.v += 1
            print("three_links", x.t.h.o.q.v)


def generic_link(g: GHolder) -> None:
    print("generic_link", g.g.n is not None, g.g.n)  # tpyc: ok
    # Right to warn: `int32 | None` truthiness also excludes 0, not only None.
    if g.g.n:  # tpyc: warning(/Truthiness check on optional/)
        print("generic_link truthy", g.g.n)
    q = g.g.q  # tpyc: ok
    if q is not None:
        q.v = 41
    if g.g.q is not None:
        print("generic_link", g.g.q.v)


def falsy_payload(g: GHolder) -> None:
    # A present falsy payload (0): not None, yet the truthy branch is skipped.
    ran = False
    if g.g.n:  # tpyc: warning(/Truthiness check on optional/)
        ran = True
    print("falsy_payload", g.g.n is not None, ran)


def main() -> None:
    two_links(Top(1))
    list_leaf(Top(5))
    three_links(Root(2))
    f = GHolder()
    f.g.n = 5
    generic_link(f)
    generic_link(GHolder())
    z = GHolder()
    z.g.n = 0
    falsy_payload(z)
