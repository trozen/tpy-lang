# A name the loop binds again: a capture, a loop variable and an `as` name have
# a type of their own at each binding, so an earlier one's class says nothing.
from typing import Iterator
from tpy import int32, readonly
from fixtures import B, C


class Plain:
    p: int32
    buf: int32
    c: C | None

    def __init__(self) -> None:
        self.p = 0
        self.buf = 0
        self.c = C(2)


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


class HasPlain:
    inner: Plain

    def __init__(self) -> None:
        self.inner = Plain()


class HasWipe:
    inner: Wipe

    def __init__(self) -> None:
        self.inner = Wipe()


class FromPlain:
    """Built from a `Plain`, so one generator variable may take both."""
    buf: int32

    def __init__(self, h: readonly[Plain]) -> None:
        self.buf = h.buf

    @property
    def p(self) -> int32:
        return 0

    @p.setter
    def p(self, v: B) -> None:
        v.c = None


class Manager:
    h: FromPlain

    def __init__(self) -> None:
        self.h = FromPlain(Plain())

    def __enter__(self) -> FromPlain:
        return self.h

    def __exit__(self, exc_type: None, exc_val: None, exc_tb: None) -> None:
        pass


class Failed(Exception):
    def __init__(self) -> None:
        super().__init__("failed")

    @property
    def p(self) -> int32:
        return 0

    @p.setter
    def p(self, v: B) -> None:
        v.c = None


def capture(o: Plain | Wipe, x: B) -> None:
    match o:
        case Plain() as g:
            g.p = 2
        case Wipe():
            pass
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("capture", v)
            except AttributeError:
                print("capture None")
            match o:
                case Wipe() as g:
                    g.p = x
                case Plain():
                    pass


# The stale capture is the root of the receiver's path.
def capture_path(o: HasPlain | HasWipe, x: B) -> None:
    match o:
        case HasPlain() as g:
            g.inner.p = 2
        case HasWipe():
            pass
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("capture path", v)
            except AttributeError:
                print("capture path None")
            match o:
                case HasWipe() as g:
                    g.inner.p = x
                case HasPlain():
                    pass


# The head of the `for` binds the captured name again.
def loop_head(o: Plain | Wipe, x: B) -> None:
    match o:
        case Plain() as g:
            g.p = 2
        case Wipe():
            pass
    if x.c is not None:
        for g in [Wipe(), Wipe()]:
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("loop head", v)
            except AttributeError:
                print("loop head None")
            g.p = x


def handler(g: Plain, x: B) -> None:
    g.p = 1
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("handler", v)
            except AttributeError:
                print("handler None")
            try:
                raise Failed()
            except Failed as g:
                g.p = x


# A nested def of the loop: its handler binds its own parameter's name again.
def nested_handler(h: Plain, x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            def run(g: Plain) -> None:
                try:
                    raise Failed()
                except Failed as g:
                    g.p = x

            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("nested handler", v)
            except AttributeError:
                print("nested handler None")
            run(h)


# The `with` of the loop binds the name again.
def with_target(m: Manager, x: B) -> Iterator[int32]:
    g = Plain()
    print("with target", g.buf)
    if x.c is not None:
        for _ in range(2):
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("with target", v)
            except AttributeError:
                print("with target None")
            with m as g:
                g.p = x
    yield 1


# The loop's own variable has the class of the elements.
def loop_head_plain(gs: list[Plain], x: B) -> None:
    if x.c is not None:
        for g in gs:
            print("loop head plain", x.c.n)  # tpyc: ok
            g.p = 2


# A path off the loop's variable starts at the elements' class, not at the one
# an earlier loop over the same name had.
def loop_head_path(ps: list[HasPlain], ws: list[HasWipe], x: B) -> None:
    for h in ps:
        h.inner.p = 2
    if x.c is not None:
        for h in ws:
            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("loop head path", v)
            except AttributeError:
                print("loop head path None")
            h.inner.p = x


def loop_head_path_plain(ps: list[HasPlain], x: B) -> None:
    if x.c is not None:
        for h in ps:
            print("loop head path plain", x.c.n)  # tpyc: ok
            h.inner.p = 3


# A nested def's own list, named like the plain one outside it.
def nested_element(gs: list[Plain], x: B, ws: list[Wipe]) -> None:
    if x.c is not None:
        for _ in range(2):
            def run(gs: list[Wipe]) -> None:
                gs[0].p = x

            try:
                v = x.c.n  # tpyc: warning(/None/)
                print("nested element", v)
            except AttributeError:
                print("nested element None")
            run(ws)


def nested_element_plain(gs: list[Plain], x: B) -> None:
    if x.c is not None:
        for _ in range(2):
            def keep(gs: list[Plain]) -> None:
                gs[0].p = 4

            print("nested element plain", x.c.n)  # tpyc: ok
            keep(gs)


# The capture is not bound again in the loop: it is the `Plain` it holds.
def in_arm(o: Plain | Wipe) -> None:
    match o:
        case Plain() as g:
            if g.c is not None:
                for i in range(2):
                    print("in arm", g.c.n)  # tpyc: ok
                    g.p = i
        case Wipe():
            pass


# A path's class is the one its fields declare.
def path_plain(o: HasPlain) -> None:
    if o.inner.c is not None:
        for i in range(2):
            print("path plain", o.inner.c.n)  # tpyc: ok
            o.inner.p = i


# A slice of a buffer that the body hands to a setter anywhere owns its bytes,
# as with a method: the second loop's `g` has a class of its own.
def slice_kept(buf: bytearray) -> None:
    for g in [Plain()]:
        s = buf[1:3]  # tpyc: type(bytes)
        g.buf = 1
        print("slice kept", s[0])
    for g in [Wipe()]:
        g.buf = buf
    print("slice kept", buf[0])


def main() -> None:
    capture(Wipe(), B(1))
    capture_path(HasWipe(), B(1))
    loop_head(Wipe(), B(1))
    handler(Plain(), B(1))
    nested_handler(Plain(), B(1))
    for _ in with_target(Manager(), B(1)):
        pass
    loop_head_plain([Plain(), Plain()], B(1))
    loop_head_path([HasPlain()], [HasWipe(), HasWipe()], B(1))
    loop_head_path_plain([HasPlain(), HasPlain()], B(1))
    nested_element([Plain()], B(1), [Wipe()])
    nested_element_plain([Plain()], B(1))
    in_arm(Plain())
    path_plain(HasPlain())
    slice_kept(bytearray(b"abcdef"))
