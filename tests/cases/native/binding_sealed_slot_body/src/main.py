# A bodied callee's protocol parameter is answered by its body -- what it
# calls -- even where the protocol itself (`Sized`) writes nothing: only a
# binding, which has no body, is answered by its signature alone. So a
# caller whose list a bodied callee clears through a writing binding binds
# it mutably, and the list is cleared as under CPython's twin.
from typing import Iterator, Protocol, Sized
from tpy import int32
from native_lib import clear_any, clear_native, look, size_of


def via_template(x: Sized) -> int32:
    clear_any(x)
    return len(x)


def via_native(x: Sized) -> int32:
    clear_native(x)
    return len(x)


def via_readonly(x: Sized) -> int32:
    look(x)
    return len(x)


def via_bodied(x: Sized) -> int32:
    return via_template(x)


class Wrapper:
    k: int32

    def __init__(self) -> None:
        self.k = 0

    def clear(self, x: Sized) -> None:
        clear_any(x)

    def via_self(self, x: Sized) -> int32:
        clear_any(x)
        return len(x)


def via_method(x: Sized) -> int32:
    w = Wrapper()
    w.clear(x)
    return len(x)


def via_generic[T: Sized](x: T) -> int32:
    clear_any(x)
    return len(x)


# Each caller hands its own list parameter on: it binds the list mutably
# exactly where the callee may clear it.
def call_template(xs: list[str]) -> int32:
    return via_template(xs)  # tpyc: ok


def call_native(xs: list[str]) -> int32:
    return via_native(xs)  # tpyc: ok


# Nothing writes the list: the `@readonly` binding answers its open `T`.
def call_readonly(xs: list[str]) -> int32:
    return via_readonly(xs)  # tpyc: ok


def call_bodied(xs: list[str]) -> int32:
    return via_bodied(xs)  # tpyc: ok


def call_method(xs: list[str]) -> int32:
    return via_method(xs)  # tpyc: ok


def call_self_method(xs: list[str]) -> int32:
    return Wrapper().via_self(xs)  # tpyc: ok


def call_generic(xs: list[str]) -> int32:
    return via_generic(xs)  # tpyc: ok


def call_binding(xs: list[str]) -> int32:
    # a binding callee is answered by its signature: `Sized` writes
    # nothing, so the list binds const
    return size_of(xs)  # tpyc: ok


# A generator body and a closure hand the list on as a function body does.
def gen_caller(xs: list[str]) -> Iterator[int32]:
    yield via_template(xs)  # tpyc: ok


def closure_caller(xs: list[str]) -> int32:
    def inner() -> int32:
        return via_template(xs)  # tpyc: ok
    return inner()


class Out(Protocol):
    def put(self, s: str) -> None: ...


class Tally:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def put(self, s: str) -> None:
        self.n += len(s)


def emit(o: Out, row: list[str]) -> None:
    # a value (`str`) parameter of a protocol method takes each element of
    # `row`: no callee writes the caller's storage through it, so `row`
    # binds const
    for s in row:
        o.put(s)  # tpyc: ok


def main() -> None:
    # a bodied callee forwarding to a writing @cpp_template / @native
    xs = ["a"]
    print("template:", call_template(xs), len(xs))
    xs = ["a"]
    print("native:", call_native(xs), len(xs))
    # ... to a readonly binding: the list stays as it was
    xs = ["a"]
    print("readonly:", call_readonly(xs), len(xs))
    # ... to another bodied callee, to a TPy method
    xs = ["a"]
    print("bodied:", call_bodied(xs), len(xs))
    xs = ["a"]
    print("method:", call_method(xs), len(xs))
    # the bodied callee is itself a method
    xs = ["a"]
    print("self method:", call_self_method(xs), len(xs))
    # a generic bodied callee
    xs = ["a"]
    print("generic:", call_generic(xs), len(xs))
    xs = ["a"]
    print("binding:", call_binding(xs), len(xs))
    xs = ["a"]
    print("generator:", list(gen_caller(xs)), len(xs))
    xs = ["a"]
    print("closure:", closure_caller(xs), len(xs))
    t = Tally()
    emit(t, ["a", "b"])
    print("value slot:", t.n)


main()
