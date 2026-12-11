# Nested defs rebinding their own str / bytes / int parameter: the incoming
# parameter is renamed and copied at entry, never assigned into the view.
import asyncio
from typing import Iterator


def text(s: str | None) -> str:
    if s is None:
        return "missing"
    return s


# Lambda-form nested defs: plain rebind of str, bytes and int.
def plain() -> None:
    def inner_s(s: str) -> int:
        s = "pre" + s * 30  # tpyc: ok
        print("nested_str", len(s), s[:5])
        return len(s)

    def inner_b(b: bytes) -> None:
        b = b + b"!" * 40  # tpyc: ok
        print("nested_bytes", len(b), b[:3])

    def inner_n(n: int) -> None:
        n = n + 1  # tpyc: ok
        print("nested_int", n)

    inner_s("a")
    inner_b(b"q")
    inner_n(5)


# Rebind forms: walrus, match arm, tuple unpack.
def forms() -> None:
    def walrus(s: str) -> None:
        if len(s := s + "w") > 1:  # tpyc: ok
            print("nested_walrus", s)

    def arm(s: str, k: int) -> None:
        match k:
            case 1:
                s = s + "one"  # tpyc: ok
            case _:
                pass
        print("nested_match", s)

    def unpack(n: int) -> None:
        n, m = n + 1, n  # tpyc: ok
        print("nested_unpack", n, m)

    # The loop condition rebinds the int parameter on every iteration.
    def countdown(n: int) -> None:
        while (n := n - 1) > 0:  # tpyc: ok
            print("nested_while", n)

    walrus("a")
    arm("x", 1)
    unpack(7)
    countdown(3)


class Host:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag

    # A nested def inside a method.
    def run(self) -> None:
        def inner(s: str) -> None:
            s = self.tag + s  # tpyc: ok
            print("nested_method", s)

        inner("z")


class Built:
    v: str

    # A nested def inside a constructor rebinds its own str parameter: only
    # the constructor's own parameters keep the rebind refusal.
    def __init__(self, tag: str) -> None:
        def inner(s: str) -> str:
            s = s + tag * 20  # tpyc: ok
            return s

        self.v = inner("a")


# Nested defs inside a generator and an async def are frame members.
def gen() -> Iterator[str]:
    def inner(t: str) -> str:
        t = "pre" + t * 30  # tpyc: ok
        return t

    yield inner("a")


async def co() -> str:
    def inner(t: str) -> str:
        t = "pre" + t * 3  # tpyc: ok
        return t

    return inner("b")


# A generator's nested helper rebinding its Optional[str] parameter to a
# computed string and passing it on; the None path passes it unchanged.
def gen_opt() -> Iterator[str]:
    def inner(s: str | None, replace: bool) -> str:
        if replace:
            s = "hello" + text(s) * 10  # tpyc: ok
        return text(s)

    yield inner(None, False)
    yield inner("word", True)


def main() -> None:
    plain()
    forms()
    Host("h").run()
    built = Built("q").v
    print("nested_ctor", len(built), built[:4])
    for v in gen():
        print("nested_gen", v)
    r = asyncio.run(co())
    print("nested_async", r)
    for opt in gen_opt():
        print("nested_gen_opt", opt)
