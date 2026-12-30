# The number stays open wherever the call stands.
import asyncio
from typing import Iterator
from tpy import ReturnException, Stringable, error_return, readonly
from fixtures import show

# module level
m = 1  # tpyc: type(int)
show("module", m)
print("module", str(m), f"{m}")
m = 5000000000  # tpyc: warning(/promoting variable to int/)
show("module", m)


class Holder:
    n: int

    # constructor body
    def __init__(self) -> None:
        i = 1  # tpyc: type(int)
        show("constructor", i)
        i = 5000000000  # tpyc: warning(/promoting variable to int/)
        show("constructor", i)
        self.n = i


class Scope:
    def __init__(self) -> None:
        pass

    def __enter__(self) -> None:
        pass

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        pass


def nested() -> None:
    def inner() -> None:
        i = 1  # tpyc: type(int)
        show("nested", i)
        i = 5000000000  # tpyc: warning(/promoting variable to int/)
        show("nested", i)
    inner()


def generator() -> Iterator[int]:
    i = 1  # tpyc: type(int)
    show("generator", i)
    yield i
    i = 5000000000  # tpyc: warning(/promoting variable to int/)
    show("generator", i)
    yield i


async def coroutine() -> None:
    i = 1  # tpyc: type(int)
    show("async", i)
    await asyncio.sleep(0)
    i = 5000000000  # tpyc: warning(/promoting variable to int/)
    show("async", i)


def comprehension() -> None:
    i = 1  # tpyc: type(int)
    print("comprehension", [str(i) for _ in range(2)])
    i = 5000000000  # tpyc: warning(/promoting variable to int/)
    print("comprehension", [str(i) for _ in range(2)])


def loop() -> None:
    i = 1  # tpyc: type(int)
    for _ in range(3):
        show("loop", i)
        i = i * 100000
    i += 5000000000  # tpyc: ok
    show("loop", i)


def blocks(n: int) -> None:
    i = 1  # tpyc: type(int)
    try:
        show("try", i)
    finally:
        show("finally", i)
    with Scope():
        show("with", i)
    match n:
        case 1:
            show("match", i)
        case _:
            pass
    i = 5000000000  # tpyc: warning(/promoting variable to int/)
    show("blocks", i)


# another argument gives `T`
def tagged[T](tag: T, x: readonly[Stringable]) -> None:
    print("tagged", tag, str(x))


class Slot[T]:
    tags: list[T]

    def __init__(self) -> None:
        self.tags = []

    def put(self, tag: T, x: readonly[Stringable]) -> None:
        self.tags.append(tag)
        print("slot", tag, str(x))


class Pinned[T]:
    tag: T

    def __init__(self, tag: T, x: readonly[Stringable]) -> None:
        self.tag = tag
        print("pinned", str(x))


def inferred() -> None:
    i = 1  # tpyc: type(int)
    xs = [1]  # tpyc: type(list[int])
    tagged("a", i)
    tagged(x=xs, tag=2)
    print(Pinned("b", i).tag)
    slot = Slot()
    slot.put("c", i)
    i = 5000000000  # tpyc: warning(/promoting variable to int/)
    xs.append(5000000000)  # tpyc: warning(/promoting variable to int/)
    tagged("a", i)
    slot.put(x=xs, tag="d")


class Refused(Exception, ReturnException):
    pass


@error_return(Refused)
def checked(n: int) -> int:
    i = 1  # tpyc: type(int)
    show("error_return", i)
    i = 5000000000  # tpyc: warning(/promoting variable to int/)
    show("error_return", i)
    if n > 1:
        raise Refused()
    return i


def main() -> None:
    print(Holder().n)
    nested()
    for v in generator():
        print("yielded", v)
    asyncio.run(coroutine())
    comprehension()
    loop()
    blocks(1)
    inferred()
    try:
        print(checked(1))
    except Refused:
        print("refused")
