# Which class a store's receiver has, where a scan runs before the store is
# analyzed: a pointer, an Optional, a union, names of a nested def, a loop's own.
from tpy import int32, Ptr
from fixtures import B


class Wipe:
    @property
    def p(self) -> int32:
        return 0

    @p.setter
    def p(self, v: B) -> None:
        v.c = None

    @property
    def buf(self) -> int32:
        return 0

    @buf.setter
    def buf(self, v: bytearray) -> None:
        v.pop(0)


class Plain:
    """`p` and `buf` are fields here."""
    p: int32
    buf: bytearray

    def __init__(self) -> None:
        self.p = 0
        self.buf = bytearray()


class Other:
    p: int32

    def __init__(self) -> None:
        self.p = 0


class Elem:
    keyed: int32

    def __init__(self) -> None:
        self.keyed = 0


def pointer(h: Ptr[Plain], x: B) -> None:
    if x.c is not None:
        for i in range(2):
            print("pointer", x.c.n)  # tpyc: ok
            h.p = i


def optional(h: Plain | None, x: B) -> None:
    if h is not None and x.c is not None:
        for i in range(2):
            print("optional", x.c.n)  # tpyc: ok
            h.p = i


def union(h: Plain | Other, x: B) -> None:
    if isinstance(h, Other) and x.c is not None:
        for i in range(2):
            print("union", x.c.n)  # tpyc: ok
            h.p = i


# `k` has no type yet at the loop's entry. A class of a module this one does not
# import has a property `keyed`, which `k` cannot be of.
def untyped(es: list[Elem], x: B) -> None:
    if x.c is not None:
        for i in range(2):
            print("untyped", x.c.n)  # tpyc: ok
            k = es[i]
            k.keyed = i


# The inner `h` is the parameter of `run`, not the enclosing one.
def shadow_param(h: Plain, g: Wipe, x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("shadow param", v)
            except AttributeError:
                print("shadow param None")

            def run(h: Wipe) -> None:
                h.p = x

            run(g)


def shadow_nested_if(h: Plain, g: Wipe, x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("shadow if", v)
            except AttributeError:
                print("shadow if None")

            def run(h: Wipe) -> None:
                if x.n > 0:
                    h.p = x

            run(g)


def shadow_local(h: Plain, g: Wipe, x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("shadow local", v)
            except AttributeError:
                print("shadow local None")

            def run() -> None:
                h = g
                h.p = x

            run()


def shadow_plain(h: Wipe, g: Plain, x: B) -> None:
    if x.c is not None:
        for i in range(2):
            print("shadow plain", x.c.n)  # tpyc: ok

            def run(h: Plain) -> None:
                h.p = i

            run(g)


# A slice of a buffer a setter may write owns its bytes.
def slice_kept(h: Wipe, buf: bytearray) -> None:
    def run() -> None:
        h.buf = buf

    s = buf[1:4]  # tpyc: type(bytes)
    run()
    print("slice", s[0], buf[1])


def slice_shadow(h: Plain, g: Wipe, buf: bytearray) -> None:
    def run(h: Wipe) -> None:
        h.buf = buf

    s = buf[1:4]  # tpyc: type(bytes)
    run(g)
    print("slice shadow", s[0], buf[1])


def slice_direct(h: Wipe, buf: bytearray) -> None:
    s = buf[1:4]  # tpyc: type(bytes)
    h.buf = buf
    print("slice direct", s[0], buf[1])


# A field store writes nothing of the buffer: the slice stays a view.
def slice_view(h: Plain, buf: bytearray) -> None:
    def run() -> None:
        h.buf = buf  # tpyc: warning(/copies bytearray into field/)

    s = buf[1:4]  # tpyc: type(BytesView)
    run()
    print("slice view", s[0])


# The receiver is a local with one binding, so its class is known.
def slice_view_local(buf: bytearray) -> None:
    h = Plain()
    s = buf[1:4]  # tpyc: type(BytesView)
    h.buf = buf  # tpyc: warning(/copies bytearray into field/)
    print("slice view local", s[0])


# The `finally` runs after the store of any part of the `try`.
def finally_after_else(h: Wipe, x: B) -> None:
    if x.c is not None:
        try:
            print("finally")
        except ValueError:
            pass
        else:
            h.p = x
        finally:
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("finally else", v)
            except AttributeError:
                print("finally else None")


def finally_after_except(h: Wipe, x: B) -> None:
    if x.c is not None:
        try:
            raise ValueError("a")
        except ValueError:
            h.p = x
        finally:
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("finally except", v)
            except AttributeError:
                print("finally except None")


def main() -> None:
    p = Plain()
    pointer(p, B(1))
    optional(p, B(1))
    union(Other(), B(1))
    untyped([Elem(), Elem()], B(1))
    shadow_param(p, Wipe(), B(1))
    shadow_nested_if(p, Wipe(), B(1))
    shadow_local(p, Wipe(), B(1))
    shadow_plain(Wipe(), p, B(1))
    slice_kept(Wipe(), bytearray(b"abcdef"))
    slice_shadow(p, Wipe(), bytearray(b"abcdef"))
    slice_direct(Wipe(), bytearray(b"abcdef"))
    slice_view(p, bytearray(b"abcdef"))
    slice_view_local(bytearray(b"abcdef"))
    finally_after_else(Wipe(), B(1))
    finally_after_except(Wipe(), B(1))
