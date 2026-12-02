# A TypeError CPython's truth test raises is raised in the arm that
# raises it, after the code CPython runs first: an Optional's None and a
# union's other member test as usual.
from typing import Any, Callable
from tpy import int32


class Attr:
    __bool__: int32 = 1


class Prop:
    @property
    def __bool__(self) -> bool:
        print("raising prop getter")
        return True


class Void:
    def __bool__(self) -> None:  # tpyc: warning(/CPython raises TypeError/)
        # the method runs: its own exception propagates
        print("raising void ran")
        raise ValueError("void")


class Ok:
    def __bool__(self) -> bool:
        return True


def no() -> bool:
    return False


class CallProp:
    @property
    def __bool__(self) -> Callable[[], bool]:
        print("raising callable prop")
        return no


def test(tag: str, f: Callable[[], bool]) -> None:
    try:
        r = f()
        print(tag, r)
    except TypeError:
        print(tag, "TypeError")
    except ValueError:
        print(tag, "ValueError")


def opt_attr(v: Attr | None) -> bool:
    return bool(v)  # tpyc: ok


def union_attr(v: Ok | Attr) -> bool:
    return bool(v)  # tpyc: ok


def opt_prop(v: Prop | None) -> bool:
    return bool(v)


def elems(xs: list[Void]) -> bool:
    return any(xs)  # tpyc: ok


def boxed(a: Any) -> bool:
    return bool(a)


def main() -> None:
    test("raising opt none", lambda: opt_attr(None))
    test("raising opt attr", lambda: opt_attr(Attr()))
    test("raising union ok", lambda: union_attr(Ok()))
    test("raising union attr", lambda: union_attr(Attr()))
    test("raising opt prop none", lambda: opt_prop(None))
    test("raising opt prop", lambda: opt_prop(Prop()))
    test("raising elems", lambda: elems([Void()]))
    a: Any = Void()
    # the lambda captures the box by value, which the warning names
    test("raising box", lambda: boxed(a))  # tpyc: warning(/copies 'a' when it is created/)
    # a property's callable value is called
    test("raising callable prop", lambda: bool(CallProp()))  # tpyc: ok
