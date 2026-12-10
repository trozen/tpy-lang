# Frame writes of pointer locals at positions the frame walks apart from a
# plain body: an f-string walrus, dead writes, a try-hoisted walrus
# binding, a `while` head walrus whose value takes a temporary, a walrus
# nested in another's value. The coroutine twins are part_frame_writes_async.
from typing import Iterator
from tpy import int32, Own, nocopy


@nocopy
class A:
    def __init__(self, n: int32) -> None:
        self.n = n

    def tick(self) -> int32:
        self.n += 1
        return self.n


def mko(v: int32) -> Own[A | None]:
    if v > 0:
        return A(v)
    return None


def total(*xs: int32) -> int32:
    n = 0
    for x in xs:
        n += x
    return n


def fstring_walrus() -> Iterator[str]:
    yield "start"
    # A walrus inside an f-string binds a frame field as any walrus does.
    s = f"{(p := A(5)).n}"  # tpyc: ok
    yield s
    p.n += 1
    t = f"{(p := A(7)).n}"
    yield t + " " + str(p.n)


def dead_write(k: int32) -> Iterator[int32]:
    yield k
    return
    # Never runs: the frame holds no slot for the write.
    try:
        if (m := mko(k)) is not None:
            yield m.n
    finally:
        pass


def dead_after_jumps(k: int32) -> Iterator[int32]:
    m = mko(1)
    for i in range(3):
        yield i
        if i == 0:
            continue
            # Never runs, after a `continue`: no slot.
            m = mko(k)
        if i == 1:
            break
            m = mko(k + 1)
    try:
        raise ValueError("stop")
        m = mko(k + 2)
    except ValueError:
        yield 9
    if m is not None:
        yield m.n


def try_else_dead(k: int32) -> Iterator[int32]:
    yield k
    try:
        yield 2
        return
    except ValueError:
        pass
    else:
        # Never runs: the try body always returns.
        # It still holds an unused slot (BUGS.md#frame-dead-write-slot).
        try:
            if (p := mko(12)) is not None:  # tpyc: ok
                yield p.n
        finally:
            pass


def hoisted_select(a: A | None, b: A | None, c: bool) -> Iterator[int32]:
    try:
        yield 0
        # The try hoists `p`; the walrus binds a borrowed parameter.
        if (p := a if c else b) is not None:  # tpyc: ok
            yield p.n
    finally:
        pass
    if p is not None:
        yield p.n


def hoisted_select_write(a: A | None, b: A | None,
                         c: bool) -> Iterator[int32]:
    try:
        yield 0
        # As above, writing through the alias into the caller's object.
        if (p := a if c else b) is not None:  # tpyc: ok
            p.n += 10
            yield p.n
    finally:
        pass
    if p is not None:
        p.n += 100
        yield p.n


def while_head_temp(calls: A) -> Iterator[int32]:
    x: A | None = A(1)
    y = x
    passes = 0
    yield 0
    # The walrus value's varargs call takes a temporary rebuilt each pass.
    while (x := A(total(calls.tick(), 10))) is not None:  # tpyc: ok
        x.n += 1
        yield x.n
        passes += 1
        if passes == 3:
            break
    if y is not None:
        yield y.n


def nested_walrus(k: int32) -> Iterator[int32]:
    p: A | None = A(1)
    q: A | None = A(2)
    a = p
    b = q
    yield 0
    # The inner walrus's write is reached through the outer's value too.
    if (p := A((q := A(k)).n)).n > 0:  # tpyc: ok
        p.n += 1
        yield p.n
        yield q.n
    if a is not None:
        yield a.n
    if b is not None:
        yield b.n


def main() -> None:
    for s in fstring_walrus():
        print("fstring", s)
    for n in dead_write(2):
        print("dead", n)
    for n in dead_after_jumps(4):
        print("dead jumps", n)
    for n in try_else_dead(1):
        print("try else dead", n)
    a = A(5)
    for n in hoisted_select(a, None, True):
        print("hoisted", n)
    for n in hoisted_select(a, None, False):
        print("hoisted none", n)
    b = A(7)
    for n in hoisted_select_write(a, b, True):
        print("hoisted write", n)
    for n in hoisted_select_write(a, b, False):
        print("hoisted write", n)
    print("hoisted write caller", a.n, b.n)
    for n in while_head_temp(A(0)):
        print("while temp", n)
    for n in nested_walrus(9):
        print("nested walrus", n)
